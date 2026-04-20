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
    - 2026-04-19 (김지우) : AsyncSession 대응을 위해 state_service 함수들(await load_agent_state 등) 비동기 마이그레이션 적용
    - 2026-04-19 (김지우) : WebSocket 엔티티 매핑 시 TAG_NAME 속성 인지 로직 보강
"""

import time
import logging
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
# from sqlalchemy.orm import Session (제거)
from sqlalchemy.ext.asyncio import AsyncSession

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
from backend.core.socket_manager import manager
from backend.services.agent_service import AgentService
from backend.services.cad_service import cad_service
from backend.services.payload_service import normalize_agent_payload, normalize_retrieved_laws
from backend.services.vector_service import hybrid_search_permanent_chunks_with_rerank
from backend.services.state_service import (
    apply_agent_execution_result,
    append_chat_message,
    append_turn_summary,
    apply_user_request,
    build_initial_state,
    confirm_pending_fixes,
    create_chat_session,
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
    cad_cache_id: Optional[str] = None
    domain: str
    active_object_ids: List[str]
    spec_document_ids: Optional[List[str]] = None
    review_mode: str = "KEC_ONLY"
    user_prompt: Optional[str] = None
    org_id: Optional[str] = None
    machine_id: Optional[str] = None

class AgentReviewResponse(BaseModel):
    status: str
    job_id: str
    message: str

# 체크리스트 요청 규격
class ChecklistRequest(BaseModel):
    spec_document_ids: List[str]

# 체크리스트 생성 엔드포인트 추가
@router.post("/agent/checklist/generate")
async def generate_checklist(body: ChecklistRequest, db: AsyncSession = Depends(get_db)):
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
    db: AsyncSession = Depends(get_db)
):
    try:
        try:
            state = await load_agent_state(db, body.session_id)
        except ValueError:
            state = build_initial_state(
                session_id=body.session_id,
                domain_type=body.domain,
                session_title=f"{body.domain} 검토",
                user_request="",
            )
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

        # org_id가 비어있으면 machine_id로 DB에서 직접 조회
        org_id = body.org_id or ""
        if not org_id and body.machine_id:
            from backend.api.routers.cad_interop import _resolve_org_device
            resolved_org, _ = await _resolve_org_device(db, body.machine_id)
            org_id = resolved_org
            logging.info(f"[agent/start] org_id 누락 → machine_id='{body.machine_id}'로 DB 조회 → org_id='{org_id}'")

        payload = {
            "active_object_ids": body.active_object_ids,
            "message": body.user_prompt,
            "retrieved_specs": retrieved_specs,
            "review_mode": body.review_mode,
            "org_id": org_id,
        }

        # 세션이 DB에 있을 때만 상태 저장
        try:
            await save_agent_state(db, body.session_id, state)
        except Exception:
            pass

        job_id = f"job_{body.session_id}_{int(time.time())}"
        cad_cache_id = body.cad_cache_id or body.session_id
        
        background_tasks.add_task(
            run_agent_background_task,
            session_id=body.session_id,
            domain=body.domain,
            payload=payload,
            job_id=job_id,
            cad_cache_id=cad_cache_id,
        )

        return AgentReviewResponse(
            status="SUCCESS",
            job_id=job_id,
            message="에이전트 검토가 백그라운드에서 시작되었습니다."
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        logging.exception("[/agent/start] 예기치 않은 오류")
        raise HTTPException(status_code=500, detail=str(exc))

async def run_agent_background_task(session_id: str, domain: str, payload: dict, job_id: str, cad_cache_id: str | None = None):
    async with SessionLocal() as db:
        try:
            # 세션이 DB에 없으면(C# GUID 등) 자동 생성 후 DB에 영구 저장
            try:
                state = await load_agent_state(db, session_id)
            except ValueError:
                logging.info("[run_agent] session_id not in DB (%s) — 자동 생성", session_id)
                await create_chat_session(
                    db, session_id, domain, session_title=f"{domain} 검토"
                )
                state = build_initial_state(
                    session_id=session_id,
                    domain_type=domain,
                    session_title=f"{domain} 검토",
                    user_request="",
                )
            _persist = True

            normalized_payload = normalize_agent_payload(payload)
            normalized_payload = merge_agent_payload_with_state(state, normalized_payload)

            # org_id를 runtime_meta에 주입 (매핑 룰 DB 조회에 필요)
            org_id = payload.get("org_id") or ""
            print(f"[Agent DEBUG] org_id 수신값='{org_id}' (payload key존재={('org_id' in payload)})")
            if org_id:
                state["runtime_meta"] = {**(state.get("runtime_meta") or {}), "org_id": org_id}
                print(f"[Agent DEBUG] org_id={org_id} → runtime_meta에 주입됨")
            else:
                print(f"[Agent DEBUG] ⚠ org_id 비어있음 — 프론트엔드 localStorage(skn23_org_id) 확인 필요")

            user_request = str(normalized_payload.get("message") or "")
            active_object_ids = list(normalized_payload.get("active_object_ids") or [])

            state = apply_user_request(state, user_request, active_object_ids)
            
            runtime_drawing_data = normalized_payload.get("drawing_data") or {}
            # /agent/start는 drawing_data를 payload에 포함하지 않으므로 Redis 캐시에서 복원
            # cad_cache_id: C#이 /cad/analyze에 보낸 키 (기존 세션과 다를 수 있음)
            cache_key = cad_cache_id or session_id
            if not runtime_drawing_data:
                runtime_drawing_data = await cad_service.get_drawing_data(cache_key)
            runtime_retrieved_laws = normalized_payload.get("retrieved_laws") or []
            state["drawing_data"] = runtime_drawing_data
            state["retrieved_laws"] = runtime_retrieved_laws
            state["retrieved_specs"] = payload.get("retrieved_specs", [])

            # 디버그: 에이전트에 전달되는 데이터 요약
            entities = (runtime_drawing_data.get("entities") or runtime_drawing_data.get("elements") or [])
            print(f"[Agent DEBUG] cache_key={cache_key}, entities={len(entities)}, "
                  f"active_ids={len(active_object_ids)}, specs={len(state['retrieved_specs'])}, "
                  f"laws={len(runtime_retrieved_laws)}")
            if entities:
                sample = entities[0]
                print(f"[Agent DEBUG] entity sample: type={sample.get('type')}, layer={sample.get('layer')}, keys={list(sample.keys())[:8]}")

            if user_request and _persist:
                message_id = await append_chat_message(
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

            if _persist:
                assistant_message_id = await append_chat_message(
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
            if _persist:
                await save_agent_state(db, session_id, state)

            # WebSocket으로 결과 전송 (C# RevCloud + React UI)
            review_result = state.get("review_result") or {}
            violations_count = len(review_result.get("violations") or [])
            final_msg = (review_result.get("final_message") or "")[:200]
            print(f"[Agent OK] session={session_id}, violations={violations_count}")
            print(f"[Agent OK] final_message: {final_msg}")
            await _send_review_websocket(session_id, state, assistant_message)

        except Exception as e:
            import traceback
            print(f"[Agent ERROR] [{job_id}]: {e}")
            traceback.print_exc()
            await manager.send_to_group(
                {"action": "ERROR", "session_id": session_id, "message": str(e)}, "ui"
            )

@router.post("/agent/context/laws", response_model=AgentLawContextResponse)
async def update_agent_law_context(
    body: AgentLawContextRequest,
    db: AsyncSession = Depends(get_db),
):
    try:
        await load_agent_state(db, body.session_id)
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
    db: AsyncSession = Depends(get_db),
):
    try:
        confirmed = await confirm_pending_fixes(db, body.session_id, body.selected_fix_ids)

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
async def execute_agent(body: AgentExecuteRequest, db: AsyncSession = Depends(get_db)):
    try:
        state = await load_agent_state(db, body.session_id)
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

        message_id = await append_chat_message(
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

        assistant_message_id = await append_chat_message(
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
        await save_agent_state(db, body.session_id, state)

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


# ── WebSocket 결과 전송 헬퍼 ──────────────────────────────────────────────────

async def _send_review_websocket(session_id: str, state: dict, reply: str) -> None:
    """
    에이전트 실행 결과를 WebSocket으로 C#(cad)과 React(ui) 양쪽에 전송합니다.

    - C# : REVIEW_RESULT → SocketMessageHandler → RevCloudDrawer + DrawingPatcher
    - React : REVIEW_RESULT_UI → useSocket → agentStore.setReviewResults()
    """
    drawing_data = state.get("drawing_data") or {}
    entities: list = drawing_data.get("entities") or drawing_data.get("elements") or []
    violations: list = (state.get("review_result") or {}).get("violations") or []
    pending_fixes: list = state.get("pending_fixes") or []

    # 엔티티 조회 테이블 (handle / id / block_name / TAG_NAME 순으로 매핑)
    entity_by: dict = {}
    for ent in entities:
        tags = (ent.get("attributes") or {}).get("TAG_NAME")
        for key in (ent.get("handle"), ent.get("id"), ent.get("block_name"), tags):
            if key and key not in entity_by:
                entity_by[key] = ent

    fix_by_equip: dict = {f.get("equipment_id", ""): f for f in pending_fixes}

    annotated_entities = []
    for v in violations:
        obj_id = v.get("object_id", "")
        ent = entity_by.get(obj_id) or {}
        fix = fix_by_equip.get(obj_id) or {}
        proposed = fix.get("proposed_fix") or {}

        annotated_entities.append({
            "handle": ent.get("handle") or fix.get("handle") or obj_id,
            "type":   ent.get("type", ""),
            "layer":  ent.get("layer", ""),
            "bbox":   ent.get("bbox"),
            "violation": {
                "id":          fix.get("fix_id") or obj_id,
                "severity":    _severity(v.get("violation_type", "")),
                "rule":        v.get("legal_reference", ""),
                "description": v.get("reason", ""),
                "suggestion":  v.get("suggestion", ""),
                "auto_fix":    _to_autofix(fix.get("action", ""), proposed),
            },
        })

    payload = {
        "session_id":         session_id,
        "reply":              reply,
        "annotated_entities": annotated_entities,
    }

    await manager.send_to_group({"action": "REVIEW_RESULT",    "payload": payload}, "cad")
    await manager.send_to_group({"action": "REVIEW_RESULT_UI", "payload": payload}, "ui")


def _severity(violation_type: str) -> str:
    if violation_type in {"pressure_overload", "fire_penetration_error", "seismic_support_error"}:
        return "Critical"
    if violation_type in {"pipe_size_mismatch", "material_mismatch", "slope_error",
                          "expansion_joint_missing", "fire_compartment_area",
                          "exit_distance_error", "voltage_drop_exceeded"}:
        return "Major"
    return "Minor"


def _to_autofix(action: str, proposed: dict) -> dict | None:
    """
    Python PendingFix.proposed_fix → C# AutoFix 스키마 변환.
    처리 불가 액션(ADD_HANGER, ADJUST_SLOPE 등)은 None 반환 → RevCloud만 표시.
    """
    a = action.upper()

    if a in ("MOVE", "MOVE_ENTITY"):
        return {"type": "MOVE", "delta_x": proposed.get("delta_x", 0.0), "delta_y": proposed.get("delta_y", 0.0)}
    if a == "CHANGE_SIZE":
        return {"type": "ATTRIBUTE", "attribute_tag": "SIZE", "new_value": str(proposed.get("required_size", ""))}
    if a == "REPLACE_MATERIAL":
        return {"type": "ATTRIBUTE", "attribute_tag": "MATERIAL", "new_value": str(proposed.get("required_material", ""))}
    if a == "DELETE":
        return {"type": "DELETE"}
    if a == "LAYER":
        return {"type": "LAYER", "new_layer": str(proposed.get("new_layer", ""))}
    if a in ("SCALE", "RESIZE"):
        sf = proposed.get("scale_factor", 1.0)
        return {"type": "SCALE", "scale_x": proposed.get("scale_x", sf), "scale_y": proposed.get("scale_y", sf)}

    return None  # ADD_HANGER / ADJUST_SLOPE 등 → 수동 검토