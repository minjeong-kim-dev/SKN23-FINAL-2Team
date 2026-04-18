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
    - 2026-04-17 (김민정) : KPI 지표 측정(eval_tracker) 연동
    - 2026-04-18 (김지우) : 프론트 REST 규격에 맞춘 /agent/start 라우터 추가 및 하이브리드 RAG 연동
    - 2026-04-19 (김지우) : 체크리스트 생성 API 추가

"""

import time
import logging
from typing import List, Optional
from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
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
from backend.core.database import get_db, SessionLocal
from backend.services.agent_service import AgentService
from backend.services.payload_service import normalize_agent_payload, normalize_retrieved_laws
from backend.services.vector_service import hybrid_search_permanent_chunks_with_rerank
from backend.services.state_service import (
    apply_agent_execution_result,
    append_chat_message,
    append_turn_summary,
    apply_user_request,
    confirm_pending_fixes,
    load_agent_state,
    merge_agent_payload_with_state,
    push_recent_chat_history,
    save_agent_state,
)
from backend.services.evaluation import eval_tracker
from backend.services.llm_service import generate_answer  # LLM 서비스 임포트 추가

router = APIRouter()
agent_service = AgentService()

class AgentReviewRequest(BaseModel):
    session_id: str
    domain: str
    active_object_ids: List[str]
    spec_document_ids: Optional[List[str]] = None
    review_mode: str = "KEC_ONLY"
    user_prompt: Optional[str] = None

class AgentReviewResponse(BaseModel):
    status: str
    job_id: str
    message: str

# 체크리스트 요청 규격
class ChecklistRequest(BaseModel):
    spec_document_ids: List[str]

# 체크리스트 생성 엔드포인트 추가
@router.post("/agent/checklist/generate")
async def generate_checklist(body: ChecklistRequest, db: Session = Depends(get_db)):
    try:
        retrieved_texts = []
        if body.spec_document_ids:
            for doc_id in body.spec_document_ids:
                chunks = await hybrid_search_permanent_chunks_with_rerank(
                    db=db,
                    query="도면 검토 시 확인해야 할 필수 체크리스트 항목",
                    document_id=doc_id,
                    domain="common",
                    rrf_limit=10,
                    final_limit=3
                )
                retrieved_texts.extend([chunk.content for chunk in chunks])

        spec_context = "\n".join(retrieved_texts) if retrieved_texts else "기본 KEC/NFSC 법규"

        system_prompt = """
        제공된 시방서 및 규정 데이터를 바탕으로, 설계자가 도면 검토 시 반드시 확인해야 할 
        'AI 자동 생성 체크리스트'를 JSON 형태로 5개 이내로 생성하십시오.

        [출력 스키마]
        {
            "checklist": [
                {
                    "id": "chk_01",
                    "category": "이격거리 | 허용전류 | 배치 | 기타",
                    "question": "체크리스트 질문 (예: 변압기 간 이격거리가 600mm 이상 확보되었습니까?)",
                    "reference": "관련 근거 규정"
                }
            ]
        }
        """

        response_data = await generate_answer(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"[참고 자료]:\n{spec_context}"}
            ],
            response_format={"type": "json_object"}
        )

        return response_data

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/agent/start", response_model=AgentReviewResponse)
async def start_agent_review(
    body: AgentReviewRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    try:
        state = load_agent_state(db, body.session_id)
        state["active_object_ids"] = body.active_object_ids
        
        query = body.user_prompt if body.user_prompt else f"{body.domain} 규정 및 시방서 검토"
        retrieved_specs = []

        if body.review_mode == "HYBRID" and body.spec_document_ids:
            for doc_id in body.spec_document_ids:
                chunks = await hybrid_search_permanent_chunks_with_rerank(
                    db=db,
                    query=query,
                    document_id=doc_id,
                    domain=body.domain,
                    rrf_limit=20,
                    final_limit=5
                )
                retrieved_specs.extend([
                    {"document_id": doc_id, "content": chunk.content, "section_id": chunk.section_id}
                    for chunk in chunks
                ])

        payload = {
            "active_object_ids": body.active_object_ids,
            "message": body.user_prompt,
            "retrieved_specs": retrieved_specs,
            "review_mode": body.review_mode,
        }

        save_agent_state(db, body.session_id, state)
        
        job_id = f"job_{body.session_id}_{int(time.time())}"
        
        background_tasks.add_task(
            run_agent_background_task,
            session_id=body.session_id,
            domain=body.domain,
            payload=payload,
            job_id=job_id
        )

        return AgentReviewResponse(
            status="SUCCESS",
            job_id=job_id,
            message="에이전트 검토가 백그라운드에서 시작되었습니다."
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

async def run_agent_background_task(session_id: str, domain: str, payload: dict, job_id: str):
    db = SessionLocal()
    try:
        state = load_agent_state(db, session_id)
        normalized_payload = normalize_agent_payload(payload)
        normalized_payload = merge_agent_payload_with_state(state, normalized_payload)

        user_request = str(normalized_payload.get("message") or "")
        active_object_ids = list(normalized_payload.get("active_object_ids") or [])

        state = apply_user_request(state, user_request, active_object_ids)
        
        runtime_drawing_data = normalized_payload.get("drawing_data") or {}
        runtime_retrieved_laws = normalized_payload.get("retrieved_laws") or []
        state["drawing_data"] = runtime_drawing_data
        state["retrieved_laws"] = runtime_retrieved_laws
        state["retrieved_specs"] = payload.get("retrieved_specs", [])

        if user_request:
            message_id = append_chat_message(
                db=db,
                session_id=session_id,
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

        start_time = time.time()
        result = await agent_service.run(
            domain,
            state,
            normalized_payload,
            db=db,
        )

        await eval_tracker.track_cad_review_metrics(
            session_id=session_id,
            domain=domain,
            agent_result=result,
            start_time=start_time,
            drawing_data=runtime_drawing_data
        )
        
        state = apply_agent_execution_result(state, result)

        assistant_message = str(
            normalized_payload.get("assistant_message")
            or state.get("review_result", {}).get("final_message")
            or f"{domain} 검토가 완료되었습니다."
        )

        assistant_message_id = append_chat_message(
            db=db,
            session_id=session_id,
            role="assistant",
            content=assistant_message,
            active_object_ids=state.get("active_object_ids", []),
        )
        state = push_recent_chat_history(
            state=state,
            message_id=assistant_message_id,
            role="assistant",
            content=assistant_message,
            active_object_ids=state.get("active_object_ids", []),
        )

        if "review_result" in state:
            state["review_result"]["final_message"] = assistant_message

        state = append_turn_summary(
            state=state,
            user_intent=user_request,
            reviewed_object_ids=state.get("active_object_ids", []),
            retrieved_law_refs=[law.get("legal_reference", "") for law in state.get("retrieved_laws", [])],
            violations_found=[item.get("reason", "") for item in state.get("review_result", {}).get("violations", [])],
            suggested_actions=state.get("review_result", {}).get("suggestions", []),
        )
        save_agent_state(db, session_id, state)

    except Exception as e:
        logging.error(f"Agent Graph Execution Failed [{job_id}]: {str(e)}")
    finally:
        db.close()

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
    try:
        confirmed = confirm_pending_fixes(db, body.session_id, body.selected_fix_ids)

        return AgentFixesConfirmResponse(
            status="success",
            session_id=body.session_id,
            selected_count=len(confirmed),
            pending_fixes=[
                PendingFixResponse(
                    fix_id=fix["fix_id"],
                    equipment_id=fix["equipment_id"],
                    violation_type=fix["violation_type"],
                    action=fix["action"],
                    description=fix["description"],
                )
                for fix in confirmed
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

        start_time = time.time()
        result = await agent_service.run(
            body.domain,
            state,
            normalized_payload,
            db=db,
        )

        await eval_tracker.track_cad_review_metrics(
            session_id=body.session_id,
            domain=body.domain,
            agent_result=result,
            start_time=start_time,
            drawing_data=runtime_drawing_data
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