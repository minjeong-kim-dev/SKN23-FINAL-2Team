"""
File    : backend/api/routers/cad_interop.py
Author  : 김지우
Create  : 2026-04-11
Description : C# AutoCAD 플러그인과 직접 통신하는 REST API 라우터

Modification History :
    - 2026-04-06 (김지우)  : C# 연동 초기 구조 생성
    - 2026-04-13 (양창일) : session 기반 CAD 데이터 처리 로직 추가 및 FT-01 로직 통합
    - 2026-04-15 (양창일) : TEXT 메모리 구조에 맞게 CAD 데이터 영속 저장 전제를 제거
    - 2026-04-15 (김지우) : 데이터 수신 확인을 위해 DB 의존성 임시 주석 처리 및 터미널 출력 추가
    - 2026-04-15 (김다빈) : CAD_DATA_READY WebSocket 추가 (React가 drawing_data를 즉시 저장할 수 있도록)
                           process_cad_analysis — mock 제거, 도메인 에이전트 실제 호출로 교체
                           session_id 없을 때 FT-01 저장만 수행 (에러 대신 graceful 처리)
"""

import json
import logging
import os
from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.core.database import SessionLocal, get_db
from backend.core.socket_manager import manager
from backend.services.payload_service import normalize_drawing_data
from backend.services.state_service import load_agent_state

FT01_SAVE_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "..", "ft01_dataset")

router = APIRouter()


def _get_domain_agent(domain: str):
    """도메인 문자열 → 에이전트 인스턴스 (지연 임포트)"""
    if domain == "arch":
        from backend.services.agents.architecture.architecture_agent import ArchitectureAgent
        return ArchitectureAgent()
    elif domain == "pipe":
        from backend.services.agents.piping.piping_agent import PipingAgent
        return PipingAgent()
    elif domain == "elec":
        from backend.services.agents.electric.electric_agent import ElectricAgent
        return ElectricAgent()
    elif domain == "fire":
        from backend.services.agents.fire.fire_agent import FireAgent
        return FireAgent()
    return None


@router.post("/analyze")
async def receive_cad_data(
    request_data: dict[str, Any],
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db), 
):
    """
    C#이 CadDataExtractor.Extract() 결과를 전송하는 엔드포인트.

    수신 후 즉시 두 가지 처리:
    1. CAD_DATA_READY → WebSocket /ws/ui → React가 drawing_data를 Zustand에 저장
       (이후 사용자가 채팅으로 요청할 때 /agent/execute payload에 포함 가능)
    2. BackgroundTask: session_id+domain이 있으면 도메인 에이전트 자동 실행
       → REVIEW_RESULT WebSocket으로 전송

    session_id가 없어도 400 에러 대신 FT-01 JSON 저장만 수행.
    """
    action  = request_data.get("action")
    payload = request_data.get("payload")
    session_id = str(
        request_data.get("session_id")
        or (payload.get("session_id") if isinstance(payload, dict) else "")
        or ""
    )

    if action != "CAD_DATA_EXTRACTED" or not payload:
        raise HTTPException(status_code=400, detail="Invalid CAD payload.")

    # 지우가 추가한 디버그용 터미널 출력
    print("\n" + "*"*50)
    print(" [DEBUG] 캐드 데이터 수신 성공")
    print(f" 세션 ID: {session_id}")
    entities = payload.get("entities", [])
    print(f" 객체 개수: {len(entities)}개")
    if entities:
        sample = entities[0]
        print(f" 샘플 객체 핸들: {sample.get('handle', 'N/A')}, 타입: {sample.get('type', 'N/A')}, 레이어: {sample.get('layer', 'N/A')}")
    print("*"*50 + "\n")

    # 세션 존재 확인 (session_id가 있을 경우만)
    domain_type = ""
    if session_id:
        try:
            state = load_agent_state(db, session_id)
            domain_type = state["session_meta"].get("domain_type", "")
        except ValueError:
            logging.warning("[cad_interop] session_id=%s not found, FT-01 only mode", session_id)
            session_id = ""

    drawing_data = normalize_drawing_data({"cad_data": payload})
    entity_count = drawing_data.get("entity_count", 0)

    # ── 1. React에 drawing_data 즉시 전달 (Zustand 저장용) ─────────────────
    await manager.send_to_group(
        {
            "action":       "CAD_DATA_READY",
            "session_id":   session_id,
            "drawing_data": drawing_data,
            "entity_count": entity_count,
        },
        "ui",
    )

    # ── 2. 분석 시작 알림 ────────────────────────────────────────────────────
    await manager.send_to_group(
        {
            "action":     "ANALYSIS_STARTED",
            "session_id": session_id,
            "message":    f"CAD 도면 수신 완료 ({entity_count}개 엔티티). 분석을 시작합니다.",
        },
        "ui",
    )

    # ── 3. 백그라운드: 실제 에이전트 분석 (session_id + domain이 있을 때만) ──
    background_tasks.add_task(
        process_cad_analysis,
        session_id=session_id,
        domain_type=domain_type,
        cad_payload=payload,
        drawing_data=drawing_data,
    )

    return {
        "status":       "success",
        "session_id":   session_id,
        "entity_count": entity_count,
        "message":      "CAD data received. Debug info printed and drawing_data sent to React.",
        "drawing_data": drawing_data,
    }


async def process_cad_analysis(
    session_id: str,
    domain_type: str,
    cad_payload: dict[str, Any],
    drawing_data: dict[str, Any],
):
    """
    백그라운드 분석 로직.

    1. FT-01: CAD JSON을 파일로 저장 (항상 실행)
    2. 도메인 에이전트 실행 (session_id + domain_type이 있을 때만)
       → 결과를 REVIEW_RESULT(C#) + REVIEW_RESULT_UI(React) WebSocket으로 전송
    """
    # ── FT-01: JSON 저장 ────────────────────────────────────────────────────
    try:
        os.makedirs(FT01_SAVE_DIR, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        sid_short = (session_id or "nosession")[:8]
        filename  = f"cad_{sid_short}_{timestamp}.json"
        save_path = os.path.join(FT01_SAVE_DIR, filename)
        
        with open(save_path, "w", encoding="utf-8") as file:
            json.dump(cad_payload, file, ensure_ascii=False)
            
        logging.info("[FT-01] CAD JSON 저장: %s", filename)
        print(f" [DEBUG] JSON 파일 저장 완료: {save_path}")
    except Exception as exc:
        logging.warning("[FT-01] JSON 저장 실패: %s", exc)

    # session_id 또는 domain이 없으면 분석 불가 — 종료
    if not session_id or not domain_type:
        logging.info("[cad_interop] session_id 또는 domain 없음 — 에이전트 분석 건너뜀")
        return

    # ── 도메인 에이전트 실행 ──────────────────────────────────────────────────
    agent = _get_domain_agent(domain_type)
    if agent is None:
        logging.warning("[cad_interop] 알 수 없는 domain: %s", domain_type)
        return

    db: Session | None = None
    try:
        db = SessionLocal()

        payload = {
            "session_id":   session_id,
            "message":      "도면이 로드되었습니다. 건축법 기준으로 전체 검토를 진행해주세요.",
            "user_request": "도면이 로드되었습니다. 건축법 기준으로 전체 검토를 진행해주세요.",
            "drawing_data": drawing_data,
            "drawing_loaded": True,
        }

        result = await agent.run(payload, db=db)

        review_result     = result.get("review_result") or {}
        pending_fixes     = result.get("pending_fixes") or []
        annotated_entities = _build_annotated_entities(pending_fixes, drawing_data)

        # ── REVIEW_RESULT → C# (RevCloud 생성) ─────────────────────────────
        await manager.send_to_group(
            {
                "action":     "REVIEW_RESULT",
                "session_id": session_id,
                "payload": {
                    "session_id":         session_id,
                    "reply":              review_result.get("final_message", ""),
                    "annotated_entities": annotated_entities,
                },
            },
            "cad",
        )

        # ── REVIEW_RESULT_UI → React (위반 카드 렌더링) ─────────────────────
        await manager.send_to_group(
            {
                "action":     "REVIEW_RESULT_UI",
                "session_id": session_id,
                "payload": {
                    "review_result": review_result,
                    "pending_fixes": pending_fixes,
                },
            },
            "ui",
        )

        viol_count = len(review_result.get("violations") or [])
        logging.info(
            "[cad_interop] %s 에이전트 분석 완료 — 위반 %d건", domain_type, viol_count
        )

    except Exception as exc:
        logging.exception("[cad_interop] 에이전트 실행 오류: %s", exc)
        print(f" [DEBUG] Background 처리 중 에러: {exc}")
        await manager.send_to_group(
            {
                "action":     "ERROR",
                "session_id": session_id,
                "message":    f"도면 분석 중 오류 발생: {exc}",
            },
            "ui",
        )
    finally:
        if db is not None:
            db.close()


def _build_annotated_entities(
    pending_fixes: list[dict],
    drawing_data: dict[str, Any],
) -> list[dict]:
    entity_map: dict[str, dict] = {
        e.get("handle", ""): e
        for e in (drawing_data.get("entities") or [])
    }

    annotated = []
    for fix in pending_fixes:
        handle = fix.get("handle") or fix.get("equipment_id") or ""
        entity = entity_map.get(handle, {})
        proposed = fix.get("proposed_fix") or {}

        annotated.append({
            "handle":    handle,
            "type":      entity.get("type", ""),
            "layer":     entity.get("layer", fix.get("violation_type", "")),
            "bbox":      entity.get("bbox"),
            "violation": {
                "id":          fix.get("fix_id", ""),
                "severity":    proposed.get("severity", "Minor"),
                "rule":        proposed.get("reason", ""),
                "description": fix.get("description", ""),
                "suggestion":  proposed.get("required_value", ""),
                "auto_fix":    _build_auto_fix(fix),
            },
        })
    return annotated


def _build_auto_fix(fix: dict) -> dict | None:
    proposed = fix.get("proposed_fix") or {}
    action   = str(proposed.get("action", "")).upper()

    if action == "SCALE":
        sf = proposed.get("scale_factor", 1.0)
        return {"type": "SCALE", "scale_x": sf, "scale_y": sf}
    elif action == "MOVE":
        return {"type": "MOVE", "delta_x": 0.0, "delta_y": 0.0}
    elif action == "DELETE":
        return {"type": "DELETE"}
    elif action == "LAYER":
        return {"type": "LAYER", "new_layer": proposed.get("new_layer", "")}
    elif action == "ATTRIBUTE":
        return {
            "type":          "ATTRIBUTE",
            "attribute_tag": proposed.get("key", ""),
            "new_value":     str(proposed.get("new_value", "")),
        }
    elif action == "GEOMETRY":
        return {"type": "GEOMETRY"}
    elif action == "ROTATE":
        return {"type": "ROTATE", "angle": proposed.get("angle_deg", 0.0)}
    elif action == "COLOR":
        return {"type": "COLOR", "new_color": proposed.get("new_color")}
    elif action == "LINETYPE":
        return {"type": "LINETYPE", "new_linetype": proposed.get("new_linetype", "")}
    elif action == "LINEWEIGHT":
        return {"type": "LINEWEIGHT", "new_lineweight": proposed.get("new_lineweight")}
    elif action == "TEXT_CONTENT":
        return {"type": "TEXT_CONTENT", "new_text": proposed.get("new_text", "")}
    elif action == "TEXT_HEIGHT":
        return {"type": "TEXT_HEIGHT", "new_height": proposed.get("new_height")}
    return None