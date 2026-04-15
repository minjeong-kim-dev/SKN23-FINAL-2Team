"""
File    : backend/services/state_service.py
Author  : 양창일
Create  : 2026-04-13
Description : chat_sessions.summary_text recent_chat 및 chat_messages 를 관리하는 공통 상태 서비스

Modification History :
    - 2026-04-13 (양창일) : AgentState 로드 저장 및 최근 문맥 관리 함수 추가
    - 2026-04-13 (양창일) : 턴 요약 및 assistant 응답 반영 함수 추가
    - 2026-04-13 (양창일) : agent 실행 결과 반영 함수 추가
    - 2026-04-13 (양창일) : CAD payload 반영 함수 추가
    - 2026-04-13 (양창일) : 세션 state 기반 payload 병합 함수 추가
    - 2026-04-13 (양창일) : retrieved_laws 반영 함수 추가
    - 2026-04-15 (양창일) : JSONB context_state 제거 후 TEXT 메모리 저장 방식으로 리팩토링
"""

import json
from typing import Any, cast

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.services.graph.nodes.memory_summary_node import build_combined_memory
from backend.services.graph.state import AgentState, ChatMessageRef, TurnSummary
from backend.services.memory_service import update_recent_chat, update_summary_text


def build_initial_state(
    session_id: str,
    domain_type: str,
    session_title: str,
    user_request: str,
    summary_text: str = "",
    recent_chat: str = "",
) -> AgentState:
    return {
        "session_meta": {
            "session_id": session_id,
            "domain_type": cast(Any, domain_type),
            "session_title": session_title,
        },
        "user_request": user_request,
        "drawing_data": {},
        "retrieved_laws": [],
        "review_result": {
            "is_violation": False,
            "violations": [],
            "suggestions": [],
            "referenced_laws": [],
            "final_message": "",
        },
        "current_step": "request_received",
        "summary_text": summary_text or "",
        "recent_chat": recent_chat or "",
        "combined_memory": build_combined_memory(summary_text or "", recent_chat or ""),
        "assistant_response": "",
        "recent_chat_history": [],
        "turn_summaries": [],
        "active_object_ids": [],
        "recent_message_ids": [],
        "pending_fixes": [],
    }


def load_agent_state(db: Session, session_id: str) -> AgentState:
    query = text(
        """
        SELECT id, domain_type, session_title, summary_text, recent_chat
        FROM chat_sessions
        WHERE id = :session_id
        """
    )
    row = db.execute(query, {"session_id": session_id}).mappings().first()
    if row is None:
        raise ValueError("Session not found")

    return build_initial_state(
        session_id=str(row["id"]),
        domain_type=str(row["domain_type"]),
        session_title=str(row["session_title"] or ""),
        user_request="",
        summary_text=str(row["summary_text"] or ""),
        recent_chat=str(row["recent_chat"] or ""),
    )


def save_agent_state(db: Session, session_id: str, state: AgentState) -> None:
    update_summary_text(db, session_id, state.get("summary_text") or "")
    update_recent_chat(db, session_id, state.get("recent_chat") or "")


def append_chat_message(
    db: Session,
    session_id: str,
    role: str,
    content: str,
    tool_calls: list[str] | None = None,
    active_object_ids: list[str] | None = None,
) -> str:
    query = text(
        """
        INSERT INTO chat_messages (session_id, role, content, tool_calls, active_object_ids)
        VALUES (
            :session_id,
            :role,
            :content,
            CAST(:tool_calls AS JSONB),
            CAST(:active_object_ids AS JSONB)
        )
        RETURNING id
        """
    )
    result = db.execute(
        query,
        {
            "session_id": session_id,
            "role": role,
            "content": content,
            "tool_calls": json.dumps(tool_calls or [], ensure_ascii=False),
            "active_object_ids": json.dumps(active_object_ids or [], ensure_ascii=False),
        },
    )
    db.commit()
    return str(result.scalar_one())


def push_recent_chat_history(
    state: AgentState,
    message_id: str,
    role: str,
    content: str,
    active_object_ids: list[str] | None = None,
    tool_calls: list[str] | None = None,
    max_items: int = 20,
) -> AgentState:
    message_ref: ChatMessageRef = {
        "message_id": message_id,
        "role": role,
        "content": content,
        "active_object_ids": active_object_ids or [],
        "tool_calls": tool_calls or [],
    }
    state["recent_chat_history"] = [*state["recent_chat_history"], message_ref][-max_items:]
    state["recent_message_ids"] = [*state["recent_message_ids"], message_id][-max_items:]
    return state


def apply_user_request(
    state: AgentState,
    user_request: str,
    active_object_ids: list[str] | None = None,
) -> AgentState:
    state["user_request"] = user_request
    state["current_step"] = "request_received"
    state["active_object_ids"] = active_object_ids or []
    return state


def append_turn_summary(
    state: AgentState,
    user_intent: str,
    reviewed_object_ids: list[str] | None = None,
    retrieved_law_refs: list[str] | None = None,
    violations_found: list[str] | None = None,
    suggested_actions: list[str] | None = None,
) -> AgentState:
    turn_summary: TurnSummary = {
        "turn_index": len(state["turn_summaries"]) + 1,
        "user_intent": user_intent,
        "reviewed_object_ids": reviewed_object_ids or [],
        "retrieved_law_refs": retrieved_law_refs or [],
        "violations_found": violations_found or [],
        "suggested_actions": suggested_actions or [],
        "step_after_turn": state["current_step"],
    }
    state["turn_summaries"] = [*state["turn_summaries"], turn_summary]
    return state


def apply_agent_execution_result(state: AgentState, result: dict[str, Any]) -> AgentState:
    state["drawing_data"] = result.get("drawing_data") or {}
    state["retrieved_laws"] = result.get("retrieved_laws") or []
    state["review_result"] = result.get("review_result") or state["review_result"]
    state["current_step"] = result.get("current_step") or state["current_step"]
    state["active_object_ids"] = result.get("active_object_ids") or state["active_object_ids"]
    state["summary_text"] = result.get("summary_text") or state["summary_text"]
    state["recent_chat"] = result.get("recent_chat") or state["recent_chat"]
    state["combined_memory"] = result.get("combined_memory") or build_combined_memory(
        state["summary_text"],
        state["recent_chat"],
    )
    state["assistant_response"] = (
        result.get("review_result", {}).get("final_message")
        or result.get("assistant_response")
        or state.get("assistant_response", "")
    )
    if result.get("pending_fixes") is not None:
        state["pending_fixes"] = result.get("pending_fixes", [])
    return state


def apply_cad_drawing_data(state: AgentState, drawing_data: dict[str, Any]) -> AgentState:
    state["drawing_data"] = drawing_data
    state["current_step"] = "drawing_parsed"
    return state


def apply_retrieved_laws(state: AgentState, retrieved_laws: list[dict[str, Any]]) -> AgentState:
    state["retrieved_laws"] = retrieved_laws
    if retrieved_laws:
        state["current_step"] = "laws_retrieved"
    return state


def merge_agent_payload_with_state(state: AgentState, payload: dict[str, Any]) -> dict[str, Any]:
    merged_payload = dict(payload)
    if not merged_payload.get("drawing_data"):
        merged_payload["drawing_data"] = state.get("drawing_data", {})
    if not merged_payload.get("retrieved_laws"):
        merged_payload["retrieved_laws"] = state.get("retrieved_laws", [])
    if not merged_payload.get("active_object_ids"):
        merged_payload["active_object_ids"] = state.get("active_object_ids", [])
    if not merged_payload.get("pending_fixes"):
        merged_payload["pending_fixes"] = state.get("pending_fixes", [])
    if not merged_payload.get("summary_text"):
        merged_payload["summary_text"] = state.get("summary_text", "")
    if not merged_payload.get("recent_chat"):
        merged_payload["recent_chat"] = state.get("recent_chat", "")
    return merged_payload
