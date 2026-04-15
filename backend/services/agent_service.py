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
"""

from __future__ import annotations

from typing import Any

from backend.api.schemas.agent import AGENT_DOMAINS, AgentDomain
from backend.services.graph.piping_review_graph import piping_review_graph
from backend.services.graph.review_graph import review_graph
from backend.services.graph.state import AgentState


class AgentService:
    async def run(
        self,
        domain: AgentDomain,
        state: AgentState,
        payload: dict[str, Any],
        db=None,
    ) -> dict[str, Any]:
        if domain not in AGENT_DOMAINS:
            raise ValueError("Invalid domain")

        graph_state: AgentState = {
            **state,
            "session_meta": {
                **state["session_meta"],
                "domain_type": domain,
            },
            "user_request": str(
                payload.get("message")
                or payload.get("user_request")
                or state.get("user_request")
                or ""
            ),
            "drawing_data": payload.get("drawing_data") or state.get("drawing_data") or {},
            "retrieved_laws": payload.get("retrieved_laws") or state.get("retrieved_laws") or [],
            "active_object_ids": list(
                payload.get("active_object_ids") or state.get("active_object_ids") or []
            ),
            "pending_fixes": list(
                payload.get("pending_fixes") or state.get("pending_fixes") or []
            ),
            "runtime_meta": {
                "org_id":   payload.get("org_id")   or (state.get("session_extra") or {}).get("org_id"),
                "spec_guid":payload.get("spec_guid") or (state.get("session_extra") or {}).get("spec_guid"),
            },
        }

        graph = piping_review_graph if domain == "pipe" else review_graph
        result_state = await graph.ainvoke(graph_state)

        return {
            "domain": domain,
            "current_step": result_state["current_step"],
            "drawing_data": result_state["drawing_data"],
            "retrieved_laws": result_state["retrieved_laws"],
            "review_result": result_state["review_result"],
            "active_object_ids": result_state["active_object_ids"],
            "summary_text": result_state.get("summary_text", ""),
            "recent_chat": result_state.get("recent_chat", ""),
            "combined_memory": result_state.get("combined_memory", ""),
            "assistant_response": result_state.get("assistant_response", ""),
            "pending_fixes": result_state.get("pending_fixes", []),
            "received_payload": payload,
        }
