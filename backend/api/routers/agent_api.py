"""
File    : backend/api/routers/agent_api.py
Author  : 양창일, 김지우
Description : 도메인별 agent 실행 요청을 받고 LangGraph review workflow 를 호출하는 API 라우터
"""

import time
import json
import logging
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks

from backend.api.deps.license_auth import get_authenticated_org_id, require_same_org
from backend.services import document_service
from backend.api.schemas.agent import (
    AgentExecuteRequest,
    AgentExecuteResponse,
    AgentFixesConfirmRequest,
    AgentFixesConfirmResponse,
    AgentLawContextRequest,
    AgentLawContextResponse,
    PendingFixResponse,
)
from backend.core.config import settings
from backend.core.database import get_db, SessionLocal
from backend.services.arch_pipe_layer_split import entity_layer_role
from backend.core.socket_manager import manager
from backend.services.agent_service import AgentService
from backend.services.cad_service import cad_service
from backend.services.payload_service import (
    CONTEXT_MODE_FULL_WITH_FOCUS,
    normalize_agent_payload,
    normalize_retrieved_laws,
)
from backend.services.vector_service import hybrid_search_permanent_chunks_with_rerank
from backend.services.cad_modification_tiers import (
    infer_modification_tier,
    merge_autofix_with_tier,
)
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
    tool_calls_from_workflow_steps,
)
from backend.services.evaluation import eval_tracker
from backend.services.llm_service import generate_answer

router = APIRouter()
agent_service = AgentService()

class AgentReviewRequest(BaseModel):
    session_id: str
    cad_cache_id: Optional[str] = None
    domain: str
    active_object_ids: List[str]
    spec_document_ids: Optional[List[str]] = None
    temp_spec_ids: Optional[List[str]] = None
    review_mode: str = "KEC_ONLY"
    user_prompt: Optional[str] = None
    org_id: Optional[str] = None
    machine_id: Optional[str] = None
    skip_classification: bool = False

class AgentReviewResponse(BaseModel):
    status: str
    job_id: str
    message: str

class ChecklistRequest(BaseModel):
    spec_document_ids: List[str]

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
    db: AsyncSession = Depends(get_db),
    auth_org_id: str = Depends(get_authenticated_org_id),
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

        # /agent/start: 빈 user_prompt + 기본문. 선택 객체가 있으면 "부분 검토" 문구(전수와 구분)
        n_sel = len(body.active_object_ids or [])
        if n_sel > 0:
            _default_review = (
                f"CAD에서 선택한 {n_sel}개 객체에 대해 {body.domain} 시방·규정 위반이 있는지 검토해 주세요."
            )
        else:
            _default_review = (
                f"도면 전체에 대해 {body.domain} 시방·규정 위반을 전수 검토해 주세요."
            )
        u = (body.user_prompt or "").strip()
        query = u or _default_review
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

        org_id = body.org_id or ""
        if not org_id and body.machine_id:
            from backend.api.routers.cad_interop import _resolve_org_device
            resolved_org, _ = await _resolve_org_device(db, body.machine_id)
            org_id = resolved_org
            logging.info(f"[agent/start] org_id 누락 → machine_id='{body.machine_id}'로 DB 조회 → org_id='{org_id}'")

        if org_id:
            require_same_org(org_id, auth_org_id)
        else:
            org_id = auth_org_id

        if body.temp_spec_ids:
            for tid in body.temp_spec_ids:
                doc_org = await document_service.get_temp_document_org(db, tid)
                if not doc_org:
                    raise HTTPException(status_code=404, detail=f"임시 시방서를 찾을 수 없습니다: {tid}")
                if doc_org != auth_org_id:
                    raise HTTPException(status_code=403, detail="temp_spec_id가 인증된 org와 일치하지 않습니다.")

        spec_guid = body.temp_spec_ids[0] if body.temp_spec_ids else None

        # ✨ [핵심 수정] LangGraph가 인식할 수 있도록 session_id, device_id 등 필수 정보 명시적 포장
        # intent_hint: 도면검토 버튼 전용 — 배관 노드에서 LLM answer로 빠지지 않고 call_review 쪽으로
        payload = {
            "session_id": body.session_id,
            "device_id": body.machine_id or "unknown",
            "active_object_ids": body.active_object_ids,
            "message": query,
            "retrieved_specs": retrieved_specs,
            "review_mode": body.review_mode,
            "org_id": org_id,
            "spec_guid": spec_guid,
            "intent_hint": "review",
            "skip_classification": body.skip_classification,
        }

        try:
            await save_agent_state(db, body.session_id, state)
        except Exception:
            pass

        job_id = f"job_{body.session_id}_{int(time.time())}"
        cad_cache_id = body.cad_cache_id or body.session_id

        # UI에 분석 시작 알림 (isAnalyzing → true)
        await manager.send_to_group(
            {"action": "ANALYSIS_STARTED", "session_id": body.session_id},
            "ui",
        )

        background_tasks.add_task(
            run_agent_background_task,
            session_id=body.session_id,
            domain=body.domain,
            payload=payload,
            job_id=job_id,
            cad_cache_id=cad_cache_id,
            skip_classification=body.skip_classification,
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


# 도메인 코드 → 한글 매핑 (DOMAIN_MISMATCH 메시지용)
_DOMAIN_KR = {"arch": "건축", "elec": "전기", "fire": "소방", "pipe": "배관"}


async def _send_progress(session_id: str, step: str, message: str):
    """UI에 실시간 진행 메시지 브로드캐스트"""
    await manager.send_to_group(
        {"action": "AGENT_PROGRESS", "session_id": session_id, "step": step, "message": message},
        "ui",
    )


async def run_agent_background_task(
    session_id: str,
    domain: str,
    payload: dict,
    job_id: str,
    cad_cache_id: str | None = None,
    skip_classification: bool = False,
):
    async with SessionLocal() as db:
        try:
            # 분석 시작 알림
            await manager.send_to_group(
                {"action": "ANALYSIS_STARTED", "session_id": session_id, "message": "분석 준비 중..."},
                "ui",
            )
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

            org_id = payload.get("org_id") or ""
            device_id = payload.get("device_id") or "unknown"
            
            spec_guid = payload.get("spec_guid") or ""
            meta_update = {"org_id": org_id, "device_id": device_id}
            if spec_guid:
                meta_update["spec_guid"] = spec_guid

            if org_id:
                state["runtime_meta"] = {**(state.get("runtime_meta") or {}), **meta_update}
            else:
                print(f"[Agent DEBUG] ⚠ org_id 비어있음 — 프론트엔드 localStorage(skn23_org_id) 확인 필요")

            user_request = str(normalized_payload.get("message") or "")
            active_object_ids = list(normalized_payload.get("active_object_ids") or [])

            state = apply_user_request(state, user_request, active_object_ids)
            
            runtime_drawing_data = normalized_payload.get("drawing_data") or {}
            cache_key = cad_cache_id or session_id
            logging.info(
                "[Agent DEBUG] drawing 조회 시작 — cache_key=%r "
                "(cad_cache_id=%r, session_id=%r)", cache_key, cad_cache_id, session_id
            )
            if not runtime_drawing_data:
                runtime_drawing_data = await cad_service.get_drawing_data(cache_key)
                entity_cnt = len(runtime_drawing_data.get("entities") or runtime_drawing_data.get("elements") or [])
                logging.info(
                    "[Agent DEBUG] Redis/S3 조회 결과 — cache_key=%r "
                    "data_keys=%s entities=%d", cache_key,
                    list(runtime_drawing_data.keys())[:6], entity_cnt
                )
            if not (runtime_drawing_data.get("focus_extraction") or {}):
                red_focus = await cad_service.get_focus_drawing(str(cache_key))
                if red_focus:
                    runtime_drawing_data = dict(runtime_drawing_data)
                    runtime_drawing_data["focus_extraction"] = red_focus
                    if not runtime_drawing_data.get("context_mode"):
                        runtime_drawing_data["context_mode"] = CONTEXT_MODE_FULL_WITH_FOCUS
            runtime_retrieved_laws = normalized_payload.get("retrieved_laws") or []
            state["drawing_data"] = runtime_drawing_data
            state["retrieved_laws"] = runtime_retrieved_laws
            state["retrieved_specs"] = payload.get("retrieved_specs", [])

            entities = (runtime_drawing_data.get("entities") or runtime_drawing_data.get("elements") or [])
            if entities:
                await _send_progress(session_id, "data_loaded", f"도면 데이터 확인 중... ({len(entities)}개 엔티티)")
            if not runtime_drawing_data or not entities:
                warn_msg = (
                    f"[Agent WARN] session={session_id}: drawing_data가 비어 있습니다. "
                    f"CAD에서 도면을 먼저 추출·전송해 주세요. (cache_key={cache_key})"
                )
                logging.warning(warn_msg)
                await manager.send_to_group(
                    {
                        "action": "DRAWING_EMPTY",
                        "session_id": session_id,
                        "message": "도면 데이터가 없습니다. AutoCAD에서 도면을 먼저 전송해 주세요.",
                    },
                    "ui",
                )
                return  # 도면 없이 에이전트 실행 불가 — 여기서 종료
            print(f"[Agent DEBUG] cache_key={cache_key}, entities={len(entities)}, "
                  f"active_ids={len(active_object_ids)}, specs={len(state['retrieved_specs'])}, "
                  f"laws={len(runtime_retrieved_laws)}")

            # ── 도메인 분류기: 사용자 선택 도메인 vs 분류기 예측 비교 ──
            if not skip_classification and runtime_drawing_data and entities:
                try:
                    from backend.services.agents.common.domain_classifier.classifier import DomainClassifier
                    clf = DomainClassifier()
                    if clf.is_loaded:
                        probabilities = clf.predict_proba(runtime_drawing_data)
                        predicted_domain = max(probabilities, key=probabilities.get)
                        predicted_prob = probabilities.get(predicted_domain, 0.0)
                        user_prob = probabilities.get(domain, 0.0)

                        logging.info(
                            f"[DomainClassifier] session={session_id} "
                            f"user_domain={domain}({user_prob:.2%}), "
                            f"predicted={predicted_domain}({predicted_prob:.2%}), "
                            f"all={probabilities}"
                        )

                        if predicted_domain != domain and predicted_prob > user_prob:
                            predicted_kr = _DOMAIN_KR.get(predicted_domain, predicted_domain)
                            user_kr = _DOMAIN_KR.get(domain, domain)
                            await manager.send_to_group(
                                {
                                    "action": "DOMAIN_MISMATCH",
                                    "session_id": session_id,
                                    "payload": {
                                        "predicted_domain": predicted_domain,
                                        "predicted_domain_kr": predicted_kr,
                                        "original_domain": domain,
                                        "original_domain_kr": user_kr,
                                        "probabilities": probabilities,
                                        "message": f"{predicted_kr} 도면으로 예측됩니다. 계속 진행하시겠습니까?",
                                    },
                                },
                                "ui",
                            )
                            logging.info(
                                f"[DomainClassifier] DOMAIN_MISMATCH 전송 — "
                                f"{user_kr}({domain}) → {predicted_kr}({predicted_domain})"
                                f" / 경고만 전송, 사용자 선택 도메인({domain})으로 계속 진행"
                            )
                            # ✅ [버그 수정] 도메인 불일치 경고를 보내되 검토는 계속 진행.
                            # 이전 코드의 return은 전체 도메인에서 검토가 아예 안 되는 주요 원인이었음.
                except Exception as clf_err:
                    logging.warning(f"[DomainClassifier] 분류 실패 (무시하고 계속): {clf_err}")
            if entities:
                sample = entities[0]
                print(f"[Agent DEBUG] entity sample: type={sample.get('type')}, layer={sample.get('layer')}, keys={list(sample.keys())[:8]}")

            if user_request and _persist:
                message_id = await append_chat_message(
                    db=db,
                    session_id=session_id,
                    role="user",
                    content=user_request,
                    tool_calls=[],
                    active_object_ids=active_object_ids,
                    message_metadata={
                        "source": "agent_start_bg",
                        "domain": domain,
                        "job_id": job_id,
                    },
                )
                state = push_recent_chat_history(
                    state=state,
                    message_id=message_id,
                    role="user",
                    content=user_request,
                    active_object_ids=active_object_ids,
                )

            domain_names = {"pipe": "배관", "electric": "전기", "arch": "건축", "fire": "소방"}
            domain_kr = domain_names.get(domain, domain)
            await _send_progress(session_id, "agent_running", f"AI {domain_kr} 에이전트 실행 중... (최대 2분 소요)")

            start_time = time.time()
            result = await agent_service.run(
                domain,
                state,
                normalized_payload,
                db=db,
            )
            await _send_progress(session_id, "finalizing", "결과 정리 중...")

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
                resp_meta = state.get("response_meta") or result.get("response_meta") or {}
                wf = resp_meta.get("invoked_workflow")
                assistant_message_id = await append_chat_message(
                    db=db,
                    session_id=session_id,
                    role="assistant",
                    content=assistant_message,
                    tool_calls=tool_calls_from_workflow_steps(wf),
                    active_object_ids=state.get("active_object_ids", []),
                    agent_name=f"{domain}_graph",
                    message_metadata=resp_meta if resp_meta else None,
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

            review_result = state.get("review_result") or {}
            n_v = len(review_result.get("violations") or [])
            n_p = len(state.get("pending_fixes") or [])
            violations_count = n_v if n_v else n_p
            final_msg = (review_result.get("final_message") or "")[:200]
            print(f"[Agent OK] session={session_id}, violations={violations_count}")
            print(f"[Agent OK] final_message: {final_msg}")

            await _send_review_websocket(session_id, state, assistant_message)
            await cad_service.delete_focus_drawing(str(session_id))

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
        if confirmed:
            audit_rows = []
            for fix in confirmed:
                pf = fix.get("proposed_fix") or {}
                tier = infer_modification_tier(pf, fix.get("action"))
                audit_rows.append({
                    "fix_id": fix.get("fix_id"),
                    "object_id": fix.get("equipment_id"),
                    "action": fix.get("action"),
                    "modification_tier": tier,
                    "proposed_fix": pf,
                })
            await append_chat_message(
                db=db,
                session_id=body.session_id,
                role="system",
                content="[CAD 수정 감사] 승인된 수정 (객체·티어·auto_fix)\n" + json.dumps(
                    audit_rows, ensure_ascii=False, indent=2
                ),
                message_metadata={"kind": "cad_modification_audit", "tier_protocol": "1-4"},
            )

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
        if not (runtime_drawing_data.get("focus_extraction") or {}):
            red_focus = await cad_service.get_focus_drawing(str(body.session_id))
            if red_focus:
                runtime_drawing_data = dict(runtime_drawing_data)
                runtime_drawing_data["focus_extraction"] = red_focus
                if not runtime_drawing_data.get("context_mode"):
                    runtime_drawing_data["context_mode"] = CONTEXT_MODE_FULL_WITH_FOCUS
        runtime_retrieved_laws = normalized_payload.get("retrieved_laws") or []
        state["drawing_data"] = runtime_drawing_data
        state["retrieved_laws"] = runtime_retrieved_laws

        message_id = await append_chat_message(
            db=db,
            session_id=body.session_id,
            role="user",
            content=user_request,
            tool_calls=[],
            active_object_ids=active_object_ids,
            message_metadata={
                "source": "agent_execute",
                "domain": str(body.domain),
            },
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

        # Bug 1: review_result가 None일 수 있으므로 .get() 방어 처리
        review_result_safe = state.get("review_result") or {}
        assistant_message = str(
            normalized_payload.get("assistant_message")
            or review_result_safe.get("final_message")
            or f"{body.domain} agent graph execution completed."
        )

        # Bug 2: active_object_ids, retrieved_laws 방어 처리
        active_object_ids_safe = state.get("active_object_ids") or []
        retrieved_laws_safe = state.get("retrieved_laws") or []

        resp_meta_exec = state.get("response_meta") or result.get("response_meta") or {}
        wf_exec = resp_meta_exec.get("invoked_workflow")
        assistant_message_id = await append_chat_message(
            db=db,
            session_id=body.session_id,
            role="assistant",
            content=assistant_message,
            tool_calls=tool_calls_from_workflow_steps(wf_exec),
            active_object_ids=active_object_ids_safe,
            agent_name=f"{body.domain}_graph",
            message_metadata=resp_meta_exec if resp_meta_exec else None,
        )
        state = push_recent_chat_history(
            state=state,
            message_id=assistant_message_id,
            role="assistant",
            content=assistant_message,
            active_object_ids=active_object_ids_safe,
        )

        if isinstance(state.get("review_result"), dict):
            state["review_result"]["final_message"] = assistant_message
        state = append_turn_summary(
            state=state,
            user_intent=user_request,
            reviewed_object_ids=active_object_ids_safe,
            retrieved_law_refs=[
                law.get("legal_reference", "") for law in retrieved_laws_safe
            ],
            violations_found=[
                item.get("reason", "") for item in review_result_safe.get("violations") or []
            ],
            suggested_actions=review_result_safe.get("suggestions") or [],
        )
        await save_agent_state(db, body.session_id, state)
        await cad_service.delete_focus_drawing(str(body.session_id))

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
                "response_meta": state.get("response_meta")
                or result.get("response_meta")
                or {},
                "received_payload": result["received_payload"],
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _entity_by_object_id(object_id: str, entities: list, entity_by: dict) -> dict:
    """
    object_id(위반의 object_id / equipment_id)로 추출 엔터티 1개를 찾는다.
    handle·id·block_name·TAG_NAME 인덱스 누락(타입 불일치 등) 시에도 풀스캔으로 보강.
    """
    if object_id is None:
        return {}
    oid = str(object_id).strip()
    if not oid:
        return {}
    e = entity_by.get(oid) or entity_by.get(object_id)
    if isinstance(e, dict) and e:
        return e
    for ent in entities or []:
        if not isinstance(ent, dict):
            continue
        tags = (ent.get("attributes") or {}).get("TAG_NAME")
        for k in (ent.get("handle"), ent.get("id"), ent.get("block_name"), tags):
            if k is not None and str(k).strip() == oid:
                return ent
    return {}


def _resolve_entity_for_violation(
    v: dict, fix: dict, entities: list, entity_by: dict
) -> dict:
    for raw in (v.get("object_id"), (fix or {}).get("equipment_id"), (fix or {}).get("handle")):
        if raw is None or raw == "":
            continue
        e = _entity_by_object_id(str(raw), entities, entity_by)
        if e:
            return e
    return {}


def _violations_from_pending_for_cad(pending_fixes: list) -> list[dict]:
    """
    review_result.violations 가 비어 있고 pending_fixes 만 DB·HITL에 있을 때
    CAD/UI RevCloud(annotated_entities) 용 dict 목록을 합성합니다.
    """
    out: list[dict] = []
    for f in pending_fixes or []:
        if not isinstance(f, dict):
            continue
        eid = str(f.get("equipment_id") or "")
        desc = str(f.get("description") or "")
        vtype = str(f.get("violation_type") or "")
        out.append({
            "object_id": eid,
            "violation_type": vtype,
            "reason": desc or (f"{vtype} (수정 대기)" if vtype else "수정 대기"),
            "legal_reference": "",
            "suggestion": desc,
            "current_value": "",
            "required_value": "",
        })
    return out


async def _send_review_websocket(session_id: str, state: dict, reply: str) -> None:
    drawing_data = state.get("drawing_data") or {}
    entities: list = drawing_data.get("entities") or drawing_data.get("elements") or []
    violations: list = (state.get("review_result") or {}).get("violations") or []
    pending_fixes: list = state.get("pending_fixes") or []
    if (not violations) and pending_fixes:
        violations = _violations_from_pending_for_cad(pending_fixes)

    entity_by: dict = {}
    for ent in entities:
        tags = (ent.get("attributes") or {}).get("TAG_NAME")
        for key in (ent.get("handle"), ent.get("id"), ent.get("block_name"), tags):
            if key and key not in entity_by:
                entity_by[key] = ent

    fix_by_equip: dict = {}
    for f in pending_fixes or []:
        if not isinstance(f, dict):
            continue
        eq = f.get("equipment_id")
        if eq is None or str(eq).strip() == "":
            continue
        fix_by_equip[str(eq).strip()] = f

    domain_type = (state.get("session_meta") or {}).get("domain_type")
    org_for_role = state.get("org_id")
    db_layer_roles: dict | None = None
    if domain_type == "pipe" and org_for_role:
        try:
            from backend.services.agents.pipe.sub.mapping import get_layer_role_map

            db_layer_roles = get_layer_role_map(str(org_for_role)) or None
        except Exception as exc:
            logging.debug("[AgentCAD] get_layer_role_map: %s", exc)
    ncs_mep = getattr(settings, "NCS_DISCIPLINE_MEP_PREFIX", True)

    annotated_entities = []
    for v in violations:
        if not isinstance(v, dict):
            continue
        obj_id = str(v.get("object_id", "") or "").strip()
        fix = fix_by_equip.get(obj_id) or {}
        ent = _resolve_entity_for_violation(v, fix, entities, entity_by)
        # 배관 전수/검토: 위반이 벽·슬라브 등 건축(arch) handle에만 묶이면 RevCloud가 "건축 위"에 뜨는 것처럼 보임.
        # UI/CAD 시각화는 MEP(및 unknown 등 검토 풀) 쪽만 대상으로 한다.
        if (
            domain_type == "pipe"
            and isinstance(ent, dict)
            and ent
            and entity_layer_role(ent, db_layer_roles, ncs_mep_prefix=ncs_mep) == "arch"
        ):
            logging.info(
                "[AgentCAD] pipe: RevCloud 제외(건축 엔티티) handle=%s layer=%s object_id=%s",
                ent.get("handle"),
                ent.get("layer"),
                obj_id,
            )
            continue
        proposed = fix.get("proposed_fix") or {}
        af = _resolve_autofix_for_cad(fix.get("action", ""), proposed)
        if af:
            af = merge_autofix_with_tier(af, proposed, fix.get("action"))

        # proposed_action fallback: ComplianceAgent가 직접 제안한 수정이 있으면 auto_fix 로 사용
        if af is None:
            pa = v.get("proposed_action")
            if isinstance(pa, dict) and pa.get("type"):
                af = _resolve_autofix_for_cad(str(pa.get("type", "")), pa)
                logging.info(
                    "[AgentCAD] proposed_action 폴백 사용: obj_id=%s type=%s new_layer=%s",
                    obj_id, pa.get("type"), pa.get("new_layer"),
                )
        tier = infer_modification_tier(
            {
                **(proposed or {}),
                **(af or {}),
                "modification_tier": (
                    v.get("modification_tier")
                    or (proposed or {}).get("modification_tier")
                    or (af or {}).get("modification_tier")
                ),
            },
            fix.get("action"),
        )


        # annotated_entities.append({
        #     "handle": ent.get("handle") or fix.get("handle") or obj_id,
        #     "type":   ent.get("type", ""),
        #     "layer":  ent.get("layer", ""),
        #     "bbox":   ent.get("bbox"),
        #     "violation": {
        #         "id":          fix.get("fix_id") or obj_id,
        #         "severity":    _severity(v.get("violation_type", "")),
        #         "rule":        v.get("legal_reference", ""),
        #         "description": v.get("reason", ""),
        #         "suggestion":  v.get("suggestion", ""),
        #         "modification_tier": tier,
        #         "auto_fix":    af,
        #     },
        _violation_dict: dict = {
            "id":          fix.get("fix_id") or obj_id,
            "severity":    _severity(v.get("violation_type", "")),
            "rule":        v.get("legal_reference", ""),
            "description": v.get("reason", ""),
            "suggestion":  v.get("suggestion", ""),
            "modification_tier": tier,
            "auto_fix":    af,
        }
        if v.get("proposed_action"):
            _violation_dict["proposed_action"] = v["proposed_action"]
        annotated_entities.append({
            "handle": ent.get("handle") or fix.get("handle") or obj_id,
            "type":   ent.get("type", ""),
            "layer":  ent.get("layer", ""),
            "bbox":   ent.get("bbox"),
            "violation": _violation_dict,
        })

    payload = {
        "session_id":         session_id,
        "reply":              reply,
        "annotated_entities": annotated_entities,
        "response_meta":     state.get("response_meta") or {},
        "review_domain":     domain_type,
    }

    logging.info(
        "[AgentCAD] REVIEW_RESULT → cad+ui: session=%s violations=%s pending_fixes=%s annotated=%s",
        session_id,
        len(violations),
        len(pending_fixes),
        len(annotated_entities),
    )
    # 실제 entity 수정은 UI→APPROVE_FIX→CAD WebSocket→DrawingPatcher (Python call_action JSON은 pending_fix/RevCloud용)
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


# ActionAgent / LLM이 proposed_fix에 이미 C# DrawingPatcher 스키마를 실은 경우 그대로 전달(색·선종류 등)
# CREATE_ENTITY / CREATE_LINE / CREATE_CIRCLE / CREATE_POLYLINE 등 CREATE_* 접두사도 포함
_CAD_AUTOFIX_TYPES = frozenset(
    "ATTRIBUTE LAYER TEXT_CONTENT TEXT_HEIGHT COLOR LINETYPE LINEWEIGHT "
    "DELETE MOVE ROTATE SCALE GEOMETRY BLOCK_REPLACE DYNAMIC_BLOCK_PARAM "
    "CREATE_ENTITY CREATE_LINE CREATE_CIRCLE CREATE_POLYLINE CREATE_BLOCK".split()
)


def _resolve_autofix_for_cad(action: str, proposed: dict) -> dict | None:
    """
    - 규정검토(revision) 경로: action + proposed(재질·구경 등) → _to_autofix
    - 액션(call_action_agent) 경로: proposed 가 이미 { type, new_color, ... } 인 경우 그대로 CAD로
    - C# System.Text.Json 은 new_color 를 JSON **숫자**로만 int?에 역직렬화 — LLM이 "1" 문자열을 주면
      null 이 되어 색이 안 바뀜. 여기서 type / new_color 를 정규화한다.
    """
    if isinstance(proposed, dict):
        t = str(proposed.get("type", "") or "").upper()
        if t in _CAD_AUTOFIX_TYPES:
            out: dict = {**proposed, "type": t}
            if t == "COLOR" and out.get("new_color") is not None:
                try:
                    out["new_color"] = int(out["new_color"])
                except (TypeError, ValueError):
                    return _to_autofix(action, proposed)
            return out
    return _to_autofix(action, proposed or {})


def _to_autofix(action: str, proposed: dict) -> dict | None:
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
    if a == "COLOR" and proposed.get("new_color") is not None:
        try:
            return {"type": "COLOR", "new_color": int(proposed.get("new_color"))}
        except (TypeError, ValueError):
            return None
    # 1단계(속성) — LLM이 auto_fix.type 을 누락하고 action+필드만 줄 때 대비
    if a in ("TEXT_CONTENT", "CHANGE_TEXT", "SET_TEXT", "MTEXT"):
        nt = proposed.get("new_text") or proposed.get("text") or proposed.get("value")
        if nt is None:
            return None
        return {"type": "TEXT_CONTENT", "new_text": str(nt)}
    if a in ("TEXT_HEIGHT",) and proposed.get("new_height") is not None:
        try:
            return {"type": "TEXT_HEIGHT", "new_height": float(proposed.get("new_height"))}
        except (TypeError, ValueError):
            return None
    if a in ("LINETYPE",) and proposed.get("new_linetype"):
        return {"type": "LINETYPE", "new_linetype": str(proposed.get("new_linetype", ""))}
    if a in ("LINEWEIGHT",) and proposed.get("new_lineweight") is not None:
        try:
            return {"type": "LINEWEIGHT", "new_lineweight": float(proposed.get("new_lineweight"))}
        except (TypeError, ValueError):
            return None
    # auto_fix.type 미기입 + new_text 만 있는 JSON
    if proposed.get("new_text") is not None:
        return {"type": "TEXT_CONTENT", "new_text": str(proposed["new_text"])}
    if a in ("BLOCK_REPLACE",) and proposed.get("new_block_name"):
        return {
            "type": "BLOCK_REPLACE",
            "new_block_name": str(proposed.get("new_block_name", "")),
        }
    if a in ("DYNAMIC_BLOCK_PARAM",) and (proposed.get("param_name") or proposed.get("parameter_name")):
        return {
            "type": "DYNAMIC_BLOCK_PARAM",
            "param_name": str(proposed.get("param_name") or proposed.get("parameter_name", "")),
            "param_value": str(proposed.get("param_value", proposed.get("value", ""))),
        }

    # ── 전기 도메인 revision 액션 ─────────────────────────────────────
    # CHANGE_CABLE_SIZE: 전선 굵기 변경 → 레이어명으로 표현 (Cable_XSQ 규칙)
    if a == "CHANGE_CABLE_SIZE":
        req = str(proposed.get("required_size", "")).strip()
        if req:
            # "4.0SQ", "4.0 SQ", "4.0sqmm" → "Cable_4.0SQ"
            import re as _re
            m = _re.search(r"(\d+(?:\.\d+)?)", req)
            sq = m.group(1) if m else req
            return {"type": "LAYER", "new_layer": f"Cable_{sq}SQ"}
        return {"type": "ATTRIBUTE", "attribute_tag": "SQ", "new_value": req}

    # CHANGE_COLOR: 전선 상색(R/S/T/N/PE) 등 색상 변경 → ACI 인덱스
    if a == "CHANGE_COLOR":
        color_map = {"RED": 1, "빨강": 1, "YELLOW": 2, "노랑": 2, "GREEN": 3, "초록": 3,
                     "CYAN": 4, "청록": 4, "BLUE": 5, "파랑": 5, "WHITE": 7, "흰색": 7,
                     "BLACK": 0, "검정": 0, "BROWN": 30, "갈색": 30}
        req_color = str(proposed.get("required_color", "")).strip().upper()
        aci = color_map.get(req_color)
        if aci is not None:
            return {"type": "COLOR", "new_color": aci}
        try:
            return {"type": "COLOR", "new_color": int(req_color)}
        except (ValueError, TypeError):
            pass
        return {"type": "ATTRIBUTE", "attribute_tag": "COLOR", "new_value": req_color}

    # CHANGE_BREAKER_CAPACITY: 차단기 용량 → 블록 속성값 변경
    if a == "CHANGE_BREAKER_CAPACITY":
        req = str(proposed.get("required_capacity", "")).strip()
        return {"type": "ATTRIBUTE", "attribute_tag": "CAPACITY", "new_value": req}

    # CHANGE_CONDUIT_SIZE: 전선관 크기 → 블록 속성값 변경
    if a == "CHANGE_CONDUIT_SIZE":
        req = str(proposed.get("required_size", "")).strip()
        return {"type": "ATTRIBUTE", "attribute_tag": "SIZE", "new_value": req}

    # UPDATE_ATTRIBUTE: 속성값 직접 변경
    if a == "UPDATE_ATTRIBUTE":
        tag = str(proposed.get("attribute_tag", "VALUE")).strip()
        val = str(proposed.get("new_value", proposed.get("required_value", ""))).strip()
        return {"type": "ATTRIBUTE", "attribute_tag": tag, "new_value": val}

    # MANUAL_REVIEW: 자동 수정 불가 — None 반환
    if a == "MANUAL_REVIEW":
        return None

    return None