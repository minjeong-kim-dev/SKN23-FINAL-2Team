"""
File    : backend/api/router/cad_interop.py
Author  : 김지우
Create  : 2026-04-11
Description : C# AutoCAD 플러그인과 직접 통신하는 REST API 엔드포인트

Modification History :
    - 2026-04-06 (김지우) : C# <-> python 구축

"""

import json
import os
from datetime import datetime
from fastapi import APIRouter, BackgroundTasks, HTTPException
from typing import Dict, Any

from backend.core.socket_manager import manager

# FT-01 데이터셋 저장 경로
FT01_SAVE_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "..", "ft01_dataset")

router = APIRouter()

@router.post("/analyze")
async def receive_cad_data(request_data: Dict[str, Any], background_tasks: BackgroundTasks):
    """
    C# 플러그인에서 추출한 도면(JSON)을 수신하고, AI 분석을 백그라운드로 실행합니다.
    """
    action = request_data.get("action")
    payload = request_data.get("payload")

    # 1. 데이터 검증
    if action != "CAD_DATA_EXTRACTED" or not payload:
        raise HTTPException(status_code=400, detail="유효하지 않은 CAD 데이터 형식입니다.")

    entity_count = payload.get("entity_count", 0)

    # 2. React(ui) 쪽에 분석 시작 알림 쏘기 (WebSocket)
    # 리액트는 이 신호를 받아서 화면에 로딩 바를 띄울 수 있습니다.
    await manager.send_to_group({
        "action": "ANALYSIS_STARTED",
        "message": f"{entity_count}개의 객체 분석을 시작합니다...",
    }, "ui")

    # 3. 백그라운드 작업 등록 (핵심!)
    # 여기서 AI 엔진을 돌리면 10~30초가 걸리더라도 C#은 응답 대기 없이 바로 풀려납니다.
    background_tasks.add_task(process_cad_analysis, payload)

    # 4. C# 플러그인에게 즉시 200 OK 응답
    return {
        "status": "success", 
        "message": "데이터 수신 완료. 백그라운드 분석 시작."
    }


async def process_cad_analysis(cad_data: Dict[str, Any]):
    """
    백그라운드에서 돌아가는 실제 AI 분석 로직.
    FT-01: 수신한 CAD JSON을 ft01_dataset/ 폴더에 저장한다.
    """
    try:
        # ── FT-01: 도면 JSON 파일 저장 ──────────────────────────────
        os.makedirs(FT01_SAVE_DIR, exist_ok=True)
        entity_count = cad_data.get("entity_count", 0)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"cad_{timestamp}_{entity_count}ent.json"
        save_path = os.path.join(FT01_SAVE_DIR, filename)
        with open(save_path, "w", encoding="utf-8") as f:
            json.dump(cad_data, f, ensure_ascii=False)

        await manager.send_to_group({
            "action": "ANALYSIS_STARTED",
            "message": f"도면 저장 완료: {filename} ({entity_count}개 entity). AI 분석 시작...",
        }, "ui")

        # TODO: 여기에 실제 에이전트 실행 코드 연결
        # 예: result = await run_architecture_agent(cad_data)
        
        # 임시 mock 결과 (에이전트 연결 전까지)
        mock_result = {
            "annotated_entities": []
        }

        # 5. 분석이 끝나면 C#과 React 양쪽에 결과 발송 (WebSocket)
        
        # C#에 쏘기: 빨간색 구름 마크(RevCloud)를 그리라고 지시
        await manager.send_to_group({
            "action": "REVIEW_RESULT",
            "payload": mock_result
        }, "cad")

        # React에 쏘기: 대시보드에 위반 카드 리스트를 띄우라고 지시
        await manager.send_to_group({
            "action": "REVIEW_RESULT_UI",
            "payload": mock_result
        }, "ui")

    except Exception as e:
        # 에러 발생 시 UI에 에러 메시지 쏘기
        await manager.send_to_group({
            "action": "ERROR",
            "message": f"분석 중 오류 발생: {str(e)}"
        }, "ui")