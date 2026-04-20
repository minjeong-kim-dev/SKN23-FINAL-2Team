"""
File    : backend/services/agent_service.py
Author  : 양창일
Create  : 2026-04-07
Description : 공통 AgentService 에서 LangGraph 기반 review workflow 를 호출하는 서비스

Modification History :
    - 2026-04-07 (양창일) : 초기 구조 생성
    - 2026-04-08 (양창일) : 고정 도메인 검증 및 공통 응답 데이터 정리
    - 2026-04-08 (양창일) : 도메인별 agent 인스턴스 연결 구조로 변경
    - 2026-04-14 (양창일) : LangGraph review graph 호출 구조로 변경
    - 2026-04-14 (양창일) : db 인자와 state 기반 실행을 함께 유지하도록 충돌 해결
    - 2026-04-17 (김지우) : WebSocket 실시간 중계를 위한 run_stream 메서드 및 전기 도메인 추가
    - 2026-04-17 (김지우) : 도메인 통합
    - 2026-04-18 (김지우) : state에 retrieved_specs(하이브리드 시방서 결과) 주입 추가
    - 2026-04-19 (김지우) : 도메인별 전용 LangGraph 모델(arch, fire, pipe, elec) 라우팅 분리 적용
    - 2026-04-19 (김지우) : AgentService 내 도메인 라우팅 및 상태 관리 로직 최적화
"""

from __future__ import annotations
from typing import Any

from sqlalchemy import text as _sa_text
from backend.api.schemas.agent import AGENT_DOMAINS, AgentDomain
from backend.services.graph.review_graph import (
    review_graph,
    piping_review_graph,
    electric_graph,
    arch_review_graph,
    fire_review_graph,
)
from backend.services.graph.state import AgentState
from backend.core.database import SessionLocal
from backend.services.state_service import append_chat_message, load_agent_state
from backend.services.memory_service import load_session_memory, update_recent_chat, update_summary_text
from backend.services.graph.nodes.memory_summary_node import (
    format_turn_text, split_turns, join_turns, summarize_oldest_turn,
    MAX_RECENT_TURNS,
)
from langchain_openai import ChatOpenAI
from backend.core.config import settings

class AgentService:
    async def run(
        self,
        domain: AgentDomain,
        state: AgentState,
        payload: dict[str, Any],
        db=None,
    ) -> dict[str, Any]:
        """기존 동기적(한 번에 반환) 실행 메서드"""
        import time as _time

        if domain not in AGENT_DOMAINS:
            raise ValueError("Invalid domain")

        graph_state: AgentState = self._build_initial_state(domain, state, payload)
        graph = self._get_domain_graph(domain)

        t0 = _time.time()
        last_t = t0
        final_state = dict(graph_state)

        print(f"[Agent TRACK] ▶ {domain} 그래프 실행 시작")
        async for event in graph.astream(graph_state):
            for node_name, state_values in event.items():
                now = _time.time()
                node_sec = now - last_t
                total_sec = now - t0
                final_state.update(state_values)
                step = state_values.get("current_step", "")
                print(f"[Agent TRACK]  {node_name:<25} {node_sec:5.1f}s  (누적 {total_sec:5.1f}s)  step={step}")
                last_t = now

        print(f"[Agent TRACK] ■ 완료 — 총 {_time.time() - t0:.1f}s")

        return self._format_result(domain, final_state, payload)

    async def run_stream(
        self,
        domain: AgentDomain,
        state: AgentState,
        payload: dict[str, Any],
        db=None,
    ):
        """웹소켓 실시간 중계(Streaming)를 위한 비동기 제너레이터.

        완료 시 검토 요약 메시지를 chat_messages에 저장하여
        같은 세션에서 재검토 시에도 이전 내역이 누적됩니다.
        """
        if domain not in AGENT_DOMAINS:
            raise ValueError("Invalid domain")

        graph_state: AgentState = self._build_initial_state(domain, state, payload)
        graph = self._get_domain_graph(domain)

        final_state = dict(graph_state)

        async for event in graph.astream(graph_state):
            for node_name, state_values in event.items():
                final_state.update(state_values)
                yield {
                    "status": "progress",
                    "node": node_name,
                    "step": state_values.get("current_step", "")
                }

        # ── 검토 완료 후 chat_messages DB 저장 ──────────────────────────────
        # 같은 세션 내 재검토 시 기존 채팅 내역 위에 결과가 누적됩니다.
        session_id = (state.get("session_meta") or {}).get("session_id") or payload.get("session_id")
        if session_id:
            review_result = final_state.get("review_result") or {}
            final_message = (
                review_result.get("final_message")
                or final_state.get("assistant_response")
                or ""
            )
            user_request = str(payload.get("message") or payload.get("user_request") or "")
            try:
                async with SessionLocal() as save_db:
                    row = await save_db.execute(
                        _sa_text("SELECT id FROM chat_sessions WHERE id = :sid"),
                        {"sid": session_id},
                    )
                    if row.scalar_one_or_none() is not None:
                        await append_chat_message(save_db, session_id, "user", user_request)
                        await append_chat_message(save_db, session_id, "assistant", final_message)
            except Exception as e:
                print(f"[run_stream DB 저장 실패] {e}")

        yield {
            "status": "complete",
            "final_state": final_state
        }


    async def chat(self, domain: AgentDomain, session_id: str, user_text: str) -> str:
        """사용자의 일반 질문을 도메인 그래프로 전달하고 텍스트 답변만 반환합니다."""
        if domain not in AGENT_DOMAINS:
            return "알 수 없는 도메인입니다."

        try:
            # 이전 대화 메모리 로드
            summary_text = ""
            recent_chat  = ""
            if session_id:
                try:
                    async with SessionLocal() as db:
                        memory = await load_session_memory(db, session_id)
                        summary_text = memory.get("summary_text", "")
                        recent_chat  = memory.get("recent_chat", "")
                except Exception:
                    pass

            # Redis에 캐시된 도면 데이터가 있으면 자동 로드
            drawing_data: dict = {}
            if session_id:
                try:
                    from backend.services.cad_service import cad_service
                    drawing_data = await cad_service.get_drawing_data(session_id) or {}
                    if drawing_data:
                        print(f"[Chat] Redis 캐시 도면 로드: session={session_id}, entities={len(drawing_data.get('entities', []))}")
                except Exception:
                    pass

            graph = self._get_domain_graph(domain)
            chat_state = {
                "session_id": session_id or "unknown",
                "org_id": "unknown",
                "device_id": "unknown",
                "user_query": user_text,
                "chat_history": [{"role": "user", "content": user_text}],
                "messages": [("user", user_text)],
                "retry_count": 0,
                "session_meta": {"session_id": session_id, "domain_type": domain},
                "user_request": user_text,
                "drawing_data": drawing_data,
                "retrieved_laws": [],
                "retrieved_specs": [],
                "pending_fixes": [],
                "summary_text": summary_text,
                "recent_chat": recent_chat,
            }

            result = await graph.ainvoke(chat_state)
            
            result_dict = result.dict() if hasattr(result, "dict") else result
            review_result = result_dict.get("review_result") or {}
            ai_response = (
                review_result.get("final_message")
                or result_dict.get("assistant_response")
                or result_dict.get("ai_response")
                or getattr(result, "ai_response", None)
                or "죄송합니다. 답변을 생성하지 못했습니다."
            )

            # DB에 대화 내역 + 롤링 메모리 저장 (세션이 이미 DB에 있을 때만)
            if session_id and (summary_text or recent_chat or True):
                try:
                    async with SessionLocal() as db:
                        # 세션 존재 여부 먼저 확인 — 없으면 저장 생략 (device_id FK 제약)
                        from sqlalchemy import text as _text
                        row = await db.execute(
                            _text("SELECT id FROM chat_sessions WHERE id = :sid"),
                            {"sid": session_id},
                        )
                        if row.scalar_one_or_none() is None:
                            raise ValueError("session not in DB")
                        await append_chat_message(db, session_id, "user", user_text)
                        await append_chat_message(db, session_id, "assistant", ai_response)

                        turns = split_turns(recent_chat)
                        turns.append(format_turn_text(user_text, ai_response))

                        if len(turns) > MAX_RECENT_TURNS:
                            oldest = turns.pop(0)
                            roll_llm = ChatOpenAI(
                                model=settings.OPENAI_MODEL_NAME,
                                api_key=settings.OPENAI_API_KEY,
                                temperature=0,
                            )
                            summarized = await summarize_oldest_turn(roll_llm, oldest)
                            summary_text = f"{summary_text}\n{summarized}".strip() if summary_text else summarized

                        recent_chat = join_turns(turns)
                        await update_recent_chat(db, session_id, recent_chat)
                        await update_summary_text(db, session_id, summary_text)

                except ValueError:
                    pass  # session_id가 DB에 없으면 저장 생략
                except Exception as e:
                    print(f"[Chat DB 저장 실패] {e}")

            return ai_response

        except Exception as e:
            print(f"[LLM Error in chat] {str(e)}")
            return "AI 모델(sLLM)과 통신하는 중 문제가 발생했습니다."


    # --- 내부 헬퍼 메서드 ---
    def _build_initial_state(self, domain, state, payload) -> AgentState:
        return {
            **state,
            "session_meta": {**(state.get("session_meta") or {}), "domain_type": domain},
            "user_request": str(payload.get("message") or payload.get("user_request") or state.get("user_request") or ""),
            "drawing_data": payload.get("drawing_data") or state.get("drawing_data") or {},
            "retrieved_laws": payload.get("retrieved_laws") or state.get("retrieved_laws") or [],
            # ✨ agent_api.py에서 하이브리드 검색 후 넘겨준 시방서 결과 매핑
            "retrieved_specs": payload.get("retrieved_specs") or state.get("retrieved_specs") or [], 
            "active_object_ids": list(payload.get("active_object_ids") or state.get("active_object_ids") or []),
            "pending_fixes": list(payload.get("pending_fixes") or state.get("pending_fixes") or []),
            "runtime_meta": {
                "org_id": payload.get("org_id") or (state.get("session_extra") or {}).get("org_id"),
                "spec_guid": payload.get("spec_guid") or (state.get("session_extra") or {}).get("spec_guid"),
            },
        }

    def _get_domain_graph(self, domain):
        if domain == "pipe": return piping_review_graph
        if domain == "elec": return electric_graph
        if domain == "arch": return arch_review_graph
        if domain == "fire": return fire_review_graph
        return review_graph

    def _format_result(self, domain, result_state, payload):
        return {
            "domain": domain,
            "current_step": result_state.get("current_step", ""),
            "drawing_data": result_state.get("drawing_data", {}),
            "retrieved_laws": result_state.get("retrieved_laws", []),
            "review_result": result_state.get("review_result", {}),
            "active_object_ids": result_state.get("active_object_ids", []),
            "pending_fixes": result_state.get("pending_fixes", []),
            "received_payload": payload,
        }