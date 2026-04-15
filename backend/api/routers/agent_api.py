"""
File    : backend/api/routers/agent_api.py
Author  : 양창일
Create  : 2026-04-07
Description : 도메인별 agent 실행 요청을 받고 LangGraph review workflow 를 호출하는 API 라우터

Modification History :
    - 2026-04-07 (양창일) : 초기 구조 생성
    - 2026-04-08 (양창일) : 응답 스키마 및 고정 도메인 검증 적용
    - 2026-04-13 (양창일) : 세션 상태 로드 저장 및 최근 문맥 반영 추가
    - 2026-04-13 (양창일) : assistant 응답 저장 및 턴 요약 누적 추가
    - 2026-04-13 (양창일) : payload 정규화 및 session state 병합 추가
    - 2026-04-13 (양창일) : retrieved_laws 세션 컨텍스트 업데이트 API 추가
    - 2026-04-14 (양창일) : agent execute 가 LangGraph review workflow 를 호출하도록 수정
    - 2026-04-14 (양창일) : fixes confirm 및 pending_fixes 응답을 유지하도록 충돌 해결
    - 2026-04-15 (양창일) : TEXT 메모리 구조에 맞게 laws 영속 저장 전제를 제거
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.schemas.agent import (
    AgentExecuteRequest,
    AgentExecuteResponse,
    AgentFixesConfirmRequest,
    AgentFixesConfirmResponse,
    AgentLawContextRequest,
    AgentLawContextResponse,
    PendingFixResponse,
)
from backend.core.database import get_db
from backend.services.agent_service import AgentService
from backend.services.payload_service import normalize_agent_payload, normalize_retrieved_laws
from backend.services.state_service import (
    apply_agent_execution_result,
    append_chat_message,
    append_turn_summary,
    apply_user_request,
    load_agent_state,
    merge_agent_payload_with_state,
    push_recent_chat_history,
    save_agent_state,
)

router = APIRouter()
agent_service = AgentService()


@router.post("/agent/context/laws", response_model=AgentLawContextResponse)
async def update_agent_law_context(
    body: AgentLawContextRequest,
    db: Session = Depends(get_db),
):
    try:
        load_agent_state(db, body.session_id)
        normalized_laws = normalize_retrieved_laws({"retrieved_laws": body.retrieved_laws})

        return AgentLawContextResponse(
            status="success",
            message="Retrieved laws validated. In TEXT memory mode, pass them again in /agent/execute payload.",
            session_id=body.session_id,
            current_step="laws_retrieved",
            referenced_laws=[law["legal_reference"] for law in normalized_laws],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/agent/fixes/confirm", response_model=AgentFixesConfirmResponse)
async def confirm_fixes(
    body: AgentFixesConfirmRequest,
    db: Session = Depends(get_db),
):
    """사용자가 선택한 수정 항목만 pending_fixes 로 갱신합니다."""
    try:
        state = load_agent_state(db, body.session_id)
        all_fixes = state.get("pending_fixes") or []
        selected_ids = set(body.selected_fix_ids)

        state["pending_fixes"] = [
            fix for fix in all_fixes if fix["fix_id"] in selected_ids
        ]
        save_agent_state(db, body.session_id, state)

        return AgentFixesConfirmResponse(
            status="success",
            session_id=body.session_id,
            selected_count=len(state["pending_fixes"]),
            pending_fixes=[
                PendingFixResponse(
                    fix_id=fix["fix_id"],
                    equipment_id=fix["equipment_id"],
                    violation_type=fix["violation_type"],
                    action=fix["action"],
                    description=fix["description"],
                )
                for fix in state["pending_fixes"]
            ],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/agent/execute", response_model=AgentExecuteResponse)
async def execute_agent(body: AgentExecuteRequest, db: Session = Depends(get_db)):
    try:
        state = load_agent_state(db, body.session_id)
        normalized_payload = normalize_agent_payload(body.payload)
        normalized_payload = merge_agent_payload_with_state(state, normalized_payload)

        user_request = str(
            normalized_payload.get("message")
            or normalized_payload.get("user_request")
            or ""
        )
        active_object_ids = list(normalized_payload.get("active_object_ids") or [])

        state = apply_user_request(state, user_request, active_object_ids)

        # TEXT memory mode 에서는 drawing_data / retrieved_laws 를 세션 DB에 영속 저장하지 않습니다.
        # 따라서 이번 실행에서만 사용할 실행 컨텍스트로 다룹니다.
        runtime_drawing_data = normalized_payload.get("drawing_data") or {}
        runtime_retrieved_laws = normalized_payload.get("retrieved_laws") or []
        state["drawing_data"] = runtime_drawing_data
        state["retrieved_laws"] = runtime_retrieved_laws

        message_id = append_chat_message(
            db=db,
            session_id=body.session_id,
            role="user",
            content=user_request,
            active_object_ids=active_object_ids,
        )
        state = push_recent_chat_history(
            state=state,
            message_id=message_id,
            role="user",
            content=user_request,
            active_object_ids=active_object_ids,
        )

        result = await agent_service.run(
            body.domain,
            state,
            normalized_payload,
            db=db,
        )
        state = apply_agent_execution_result(state, result)

        assistant_message = str(
            normalized_payload.get("assistant_message")
            or state["review_result"]["final_message"]
            or f"{body.domain} agent graph execution completed."
        )

        assistant_message_id = append_chat_message(
            db=db,
            session_id=body.session_id,
            role="assistant",
            content=assistant_message,
            active_object_ids=state["active_object_ids"],
        )
        state = push_recent_chat_history(
            state=state,
            message_id=assistant_message_id,
            role="assistant",
            content=assistant_message,
            active_object_ids=state["active_object_ids"],
        )

        state["review_result"]["final_message"] = assistant_message
        state = append_turn_summary(
            state=state,
            user_intent=user_request,
            reviewed_object_ids=state["active_object_ids"],
            retrieved_law_refs=[law["legal_reference"] for law in state["retrieved_laws"]],
            violations_found=[
                item["reason"] for item in state["review_result"]["violations"]
            ],
            suggested_actions=state["review_result"]["suggestions"],
        )
        save_agent_state(db, body.session_id, state)

        return AgentExecuteResponse(
            status="success",
            message=f"{body.domain} agent graph executed successfully",
            data={
                "session_id": body.session_id,
                "domain": result["domain"],
                "current_step": state["current_step"],
                "active_object_ids": state["active_object_ids"],
                "referenced_laws": state["review_result"]["referenced_laws"],
                "review_result": state["review_result"],
                "pending_fixes": state.get("pending_fixes", []),
                "received_payload": result["received_payload"],
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
