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
"""
from __future__ import annotations
from typing import Any

from backend.api.schemas.agent import AGENT_DOMAINS, AgentDomain
from backend.services.graph.review_graph import review_graph

from backend.services.graph.piping_review_graph import piping_review_graph
from backend.services.graph.electric_review_graph import electric_graph

from backend.services.graph.state import AgentState

class AgentService:
    async def run(
        self,
        domain: AgentDomain,
        state: AgentState,
        payload: dict[str, Any],
        db=None,
    ) -> dict[str, Any]:
        """기존 동기적(한 번에 반환) 실행 메서드"""
        if domain not in AGENT_DOMAINS:
            raise ValueError("Invalid domain")

        graph_state: AgentState = self._build_initial_state(domain, state, payload)
        graph = self._get_domain_graph(domain)
        result_state = await graph.ainvoke(graph_state)

        return self._format_result(domain, result_state, payload)

    async def run_stream(
        self,
        domain: AgentDomain,
        state: AgentState,
        payload: dict[str, Any],
        db=None,
    ):
        """웹소켓 실시간 중계(Streaming)를 위한 비동기 제너레이터"""
        if domain not in AGENT_DOMAINS:
            raise ValueError("Invalid domain")

        graph_state: AgentState = self._build_initial_state(domain, state, payload)
        graph = self._get_domain_graph(domain)

        final_state = graph_state

        # LangGraph의 각 노드가 끝날 때마다 상태를 yield (방출)
        async for event in graph.astream(graph_state):
            for node_name, state_values in event.items():
                final_state.update(state_values)
                yield {
                    "status": "progress",
                    "node": node_name,
                    "step": state_values.get("current_step", "")
                }

        # 전체 실행이 끝나면 최종 결과를 yield
        yield {
            "status": "complete",
            "final_state": final_state
        }


    async def chat(self, domain: AgentDomain, session_id: str, user_text: str) -> str:
        """사용자의 일반 질문을 sLLM에 전달하고 텍스트 답변만 반환합니다."""
        if domain not in AGENT_DOMAINS:
            return "알 수 없는 도메인입니다."

        try:
            graph = self._get_domain_graph(domain)
            
            # 채팅용 가벼운 State 구성
            chat_state = {
                "messages": [("user", user_text)], 
                "retry_count": 0,
                "session_meta": {"session_id": session_id, "domain_type": domain},
                "user_request": user_text,
                "drawing_data": {}, # 도면 분석이 아니므로 비워둠
                "retrieved_laws": [],
                "pending_fixes": []
            }
            
            # 그래프 동기 실행 (스트리밍 없이 답변만 뚝딱 생성)
            result = await graph.ainvoke(chat_state)
            
            # LangGraph 결과물에서 최종 메시지만 추출
            # (지우님의 AgentState 구조에 맞춰져 있습니다)
            review_result = result.get("review_result", {})
            ai_response = review_result.get("final_message", "죄송합니다. 답변을 생성하지 못했습니다.")
            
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
        return review_graph # 소방, 건축은 파일 없어서 공통 로직 사용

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