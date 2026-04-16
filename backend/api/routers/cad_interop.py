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
    - 2026-04-15 (김지우) : JSON 추출 테스트를 위해 모든 DB 연결(get_db, SessionLocal) 및 에이전트 호출 완전 주석 처리
    - 2026-04-16 (김지우) : C# AutoCAD 플러그인과 통신하여 데이터를 받고 하이브리드 저장소 및 AI 분석 트리거
"""
"""
File    : backend/api/routers/cad_interop.py
Author  : 김지우
Description : C# AutoCAD 플러그인과 통신하여 데이터를 받고 하이브리드 저장소 및 AI 분석 트리거
"""

import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException

from backend.core.socket_manager import manager
from backend.services.payload_service import normalize_drawing_data
# 하이브리드 저장소 서비스 임포트
from backend.services.cad_service import cad_service

router = APIRouter()

@router.post("/analyze")
async def analyze_cad(payload: dict, background_tasks: BackgroundTasks):
    """
    C# 플러그인으로부터 도면 데이터를 수신하는 메인 엔드포인트
    """
    action = payload.get("action")
    cad_data = payload.get("payload") # C#에서 보낸 실제 데이터 뭉치
    session_id = payload.get("session_id")

    if action != "CAD_DATA_EXTRACTED" or not cad_data:
        raise HTTPException(status_code=400, detail="Invalid CAD payload.")

    # 1. 데이터 정규화 (MTEXT 정리 등)
    drawing_data = normalize_drawing_data({"cad_data": cad_data})
    entity_count = drawing_data.get("entity_count", 0)

    # 2. 하이브리드 저장 (Redis 캐시 + S3 영구저장) 백그라운드 처리
    # 이 과정에서 FT-01 데이터셋이 S3에 쌓이게 됩니다.
    background_tasks.add_task(cad_service.process_and_cache, session_id, drawing_data)

    # 3. React UI에 도면 수신 완료 및 분석 시작 알림 (WebSocket)
    await manager.send_to_group(
        {
            "action": "CAD_DATA_READY",
            "session_id": session_id,
            "drawing_data": drawing_data,
            "entity_count": entity_count,
        },
        "ui",
    )

    # 4. 백그라운드: 실제 AI 에이전트 분석 실행
    background_tasks.add_task(
        process_cad_analysis,
        session_id=session_id,
        drawing_data=drawing_data,
    )

    return {
        "status": "success",
        "session_id": session_id,
        "message": "CAD data received. Storage and analysis started in background."
    }


async def process_cad_analysis(session_id: str, drawing_data: dict[str, Any]):
    """
    AI 에이전트(Piping, Arch 등)를 호출하여 도면을 검토하는 로직
    """
    # 현재는 JSON 추출 및 저장 테스트 단계이므로 로그만 남기고 종료합니다.
    # 추후 AI 분석 로직 복구 시 이 아래에 agent.run() 코드를 위치시킵니다.
    logging.info("[Analysis] AI 분석 대기 중: session_id=%s", session_id)
    print(f"📊 [DEBUG] AI 분석 프로세스 시작 (세션: {session_id})")
    
    # 향후 구현 예시:
    # 1. Redis에서 캐시된 데이터 확인
    # 2. 도메인별 에이전트 호출 (PipingAgent 등)
    # 3. 결과(pending_fixes) DB 저장 및 WebSocket 전송
    return