"""
File    : backend/api/routers/cad_interop.py
Author  : 김지우
Create  : 2026-04-11
Description : C# AutoCAD 플러그인과 직접 통신하는 REST API 라우터

Modification History :
    - 2026-04-06 (김지우) : C# 연동 초기 구조 생성
    - 2026-04-13 (양창일) : session 기반 CAD 데이터 처리 로직 추가 및 FT-01 로직 통합
    - 2026-04-15 (양창일) : TEXT 메모리 구조에 맞게 CAD 데이터 영속 저장 전제를 제거
    - 2026-04-15 (김지우) : 데이터 수신 확인을 위해 DB 의존성 임시 주석 처리 및 터미널 출력 추가
"""

import json
import os
from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
# from sqlalchemy.orm import Session
# from backend.core.database import get_db

from backend.core.socket_manager import manager
from backend.services.payload_service import normalize_drawing_data
# from backend.services.state_service import load_agent_state

FT01_SAVE_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "..", "ft01_dataset")

router = APIRouter()

@router.post("/analyze")
async def receive_cad_data(
    request_data: dict[str, Any],
    background_tasks: BackgroundTasks,
    # db: Session = Depends(get_db), 
):
    action = request_data.get("action")
    payload = request_data.get("payload")
    session_id = str(
        request_data.get("session_id")
        or (payload.get("session_id") if payload else "")
        or ""
    )

    if action != "CAD_DATA_EXTRACTED" or not payload:
        raise HTTPException(status_code=400, detail="Invalid CAD payload.")
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required.")

    # load_agent_state(db, session_id)

    print("\n" + "*"*50)
    print(" [DEBUG] 캐드 데이터 수신 성공 (DB 우회 모드)")
    print(f" 세션 ID: {session_id}")
    entities = payload.get("entities", [])
    print(f" 객체 개수: {len(entities)}개")
    if entities:
        sample = entities[0]
        print(f" 샘플 객체 핸들: {sample.get('handle', 'N/A')}, 타입: {sample.get('type', 'N/A')}, 레이어: {sample.get('layer', 'N/A')}")
    print("*"*50 + "\n")

    drawing_data = normalize_drawing_data({"cad_data": payload})
    entity_count = drawing_data.get("entity_count", 0)

    await manager.send_to_group(
        {
            "action": "ANALYSIS_STARTED",
            "session_id": session_id,
            "message": f"Started CAD analysis for {entity_count} entities.",
        },
        "ui",
    )

    background_tasks.add_task(process_cad_analysis, session_id, payload)

    return {
        "status": "success",
        "session_id": session_id,
        "message": "CAD data received (DB Mocked). In TEXT memory mode, pass normalized drawing_data again in /agent/execute payload.",
        "drawing_data": drawing_data,
    }


async def process_cad_analysis(session_id: str, cad_data: dict[str, Any]):
    try:
        os.makedirs(FT01_SAVE_DIR, exist_ok=True)
        entities = cad_data.get("entities", [])
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"cad_{session_id}_{timestamp}.json"
        save_path = os.path.join(FT01_SAVE_DIR, filename)

        with open(save_path, "w", encoding="utf-8") as file:
            json.dump(cad_data, file, ensure_ascii=False)
            
        print(f" [DEBUG] JSON 파일 저장 완료: {save_path}")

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
        print(f" [DEBUG] Background 처리 중 에러: {exc}")
        await manager.send_to_group(
            {
                "action": "ERROR",
                "session_id": session_id,
                "message": f"CAD analysis failed: {str(exc)}",
            },
            "ui",
        )