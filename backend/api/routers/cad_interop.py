"""
File    : backend/api/routers/cad_interop.py
Author  : 김지우
Create  : 2026-04-11
Description : C# AutoCAD 플러그인과 직접 통신하는 REST API 라우터 (데이터 수신 및 저장 전용)

Modification History :
    - 2026-04-06 (김지우) : C# 연동 초기 구조 생성
    - 2026-04-13 (양창일) : session 기반 CAD 데이터 처리 로직 추가 및 FT-01 로직 통합
    - 2026-04-15 (양창일) : TEXT 메모리 구조에 맞게 CAD 데이터 영속 저장 전제를 제거
    - 2026-04-15 (김다빈) : CAD_DATA_READY WebSocket 추가
    - 2026-04-16 (김지우) : C# AutoCAD 플러그인과 통신하여 데이터를 받고 하이브리드 저장소 캐싱
    - 2026-04-17 (김지우) : AI 분석 로직 제거 (UI의 WebSocket 트리거 방식으로 흐름 일원화)
    - 2026-04-18 (김지우) : active_object_ids 추출 및 WebSocket 페이로드에 포함
"""

import logging
from typing import Any
from fastapi import APIRouter, BackgroundTasks, HTTPException

from backend.core.socket_manager import manager
from backend.services.payload_service import normalize_drawing_data
from backend.services.cad_service import cad_service

router = APIRouter()

@router.post("/analyze")
async def analyze_cad(payload: dict, background_tasks: BackgroundTasks):
    """
    C# 플러그인으로부터 도면 데이터를 수신하는 메인 엔드포인트.
    수신된 데이터는 Redis에 캐싱되고 S3에 저장되며, UI에 완료 알림을 보냅니다.
    """
    action = payload.get("action")
    raw_payload = payload.get("payload") or {}
    cad_data = raw_payload.get("drawing_data") or raw_payload 
    active_object_ids = raw_payload.get("active_object_ids", [])
    session_id = payload.get("session_id")

    # 1. 유효성 검사
    if action != "CAD_DATA_EXTRACTED" or not cad_data:
        logging.warning(f"[CAD Interop] 잘못된 요청 수신: session_id={session_id}")
        raise HTTPException(status_code=400, detail="Invalid CAD payload.")

    try:
        # 2. 데이터 정규화 (MTEXT 정리, 좌표 데이터 구조화 등)
        drawing_data = normalize_drawing_data({"cad_data": cad_data})
        entity_count = drawing_data.get("entity_count", 0)

        # 3. Redis 캐시는 즉시 저장 (agent/start가 drawing_data를 즉시 읽을 수 있도록)
        await cad_service.cache_drawing(session_id, drawing_data)
        # S3 영구 저장은 백그라운드 (느려도 무방)
        background_tasks.add_task(cad_service.save_to_s3, session_id, drawing_data)

        # 4. React UI에 도면 수신 완료 알림 전송 (WebSocket)
        # UI는 이 신호를 받고 '분석 시작' 버튼을 활성화하거나 사용자에게 알립니다.
        await manager.send_to_group(
            {
                "action": "CAD_DATA_READY",
                "session_id": session_id,
                "entity_count": entity_count,
                "payload": {"active_object_ids": active_object_ids},
            },
            "ui",
        )

        logging.info(f"[CAD Interop] 데이터 처리 성공: session_id={session_id}, entities={entity_count}")

        return {
            "status": "success",
            "session_id": session_id,
            "message": "CAD data received and storage process started."
        }

    except Exception as e:
        logging.error(f"[CAD Interop] 데이터 처리 중 오류 발생: {str(e)}")
        raise HTTPException(status_code=500, detail="Internal server error during data processing.")