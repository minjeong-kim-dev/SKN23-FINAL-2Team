"""
File    : backend/api/routers/cad_interop.py
Author  : 양창일
Create  : 2026-04-11
Description : C# AutoCAD 플러그인과 직접 통신하는 REST API 라우터

Modification History :
    - 2026-04-06 (김지윤) : C# 연동 초기 구조 생성
    - 2026-04-13 (양창일) : session 기반 CAD 데이터 상태 반영 로직 추가 및 FT-01 저장 로직 통합
"""

import json
import os
from datetime import datetime
from typing import Dict, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.core.database import get_db
from backend.core.socket_manager import manager
from backend.services.payload_service import normalize_drawing_data
from backend.services.state_service import (
    apply_cad_drawing_data,
    load_agent_state,
    save_agent_state,
)

# FT-01 데이터셋 저장 경로
FT01_SAVE_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "..", "ft01_dataset")

router = APIRouter()


@router.post("/analyze")
async def receive_cad_data(
    request_data: dict[str, Any],
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    action = request_data.get("action")
    payload = request_data.get("payload")
    session_id = str(request_data.get("session_id") or (payload.get("session_id") if payload else "") or "")

    if action != "CAD_DATA_EXTRACTED" or not payload:
        raise HTTPException(status_code=400, detail="Invalid CAD payload.")
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required.")

    # 1. 데이터 정규화 및 DB 상태 업데이트
    drawing_data = normalize_drawing_data({"cad_data": payload})
    entity_count = drawing_data.get("entity_count", 0)

    state = load_agent_state(db, session_id)
    state = apply_cad_drawing_data(state, drawing_data)
    save_agent_state(db, session_id, state)

    # 2. UI에 분석 시작 알림 전송
    await manager.send_to_group(
        {
            "action": "ANALYSIS_STARTED",
            "session_id": session_id,
            "message": f"Started CAD analysis for {entity_count} entities.",
        },
        "ui",
    )

    # 3. 백그라운드 작업 등록 (파일 저장 + AI 분석 시뮬레이션)
    background_tasks.add_task(process_cad_analysis, session_id, payload)

    return {
        "status": "success",
        "session_id": session_id,
        "message": "CAD data received and stored in session state.",
    }


async def process_cad_analysis(session_id: str, cad_data: Dict[str, Any]):
    """
    백그라운드 분석 로직:
    - FT-01: 수신한 CAD JSON을 파일로 저장
    - 분석 결과 생성 및 CAD/UI 릴레이
    """
    try:
        # --- FT-01: 도면 JSON 파일 저장 로직 ---
        os.makedirs(FT01_SAVE_DIR, exist_ok=True)
        entity_count = cad_data.get("entity_count", 0)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"cad_{session_id}_{timestamp}.json"
        save_path = os.path.join(FT01_SAVE_DIR, filename)
        
        with open(save_path, "w", encoding="utf-8") as f:
            json.dump(cad_data, f, ensure_ascii=False)

        # --- AI 분석 결과 생성 (Mock) ---
        entities = cad_data.get("entities", [])
        first_handle = ""
        if entities:
            first_handle = str(entities[0].get("handle", entities[0].get("object_id", "")))

        mock_result = {
            "annotated_entities": [
                {
                    "handle": first_handle,
                    "violation": {
                        "id": "V001",
                        "description": f"Review item detected from {filename}",
                    },
                }
            ]
        }

        # --- 결과 전송 (CAD & UI) ---
        await manager.send_to_group(
            {
                "action": "REVIEW_RESULT",
                "session_id": session_id,
                "payload": mock_result,
            },
            "cad",
        )

        await manager.send_to_group(
            {
                "action": "REVIEW_RESULT_UI",
                "session_id": session_id,
                "payload": mock_result,
            },
            "ui",
        )

    except Exception as exc:
        await manager.send_to_group(
            {
                "action": "ERROR",
                "session_id": session_id,
                "message": f"CAD analysis failed: {str(exc)}",
            },
            "ui",
        )