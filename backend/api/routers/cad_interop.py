"""
File    : backend/api/router/cad_interop.py
Author  : 김지우
Create  : 2026-04-11
Description : C# AutoCAD 플러그인과 직접 통신하는 REST API 엔드포인트

Modification History :
    - 2026-04-06 (김지우) : C# <-> python 구축

"""

from fastapi import APIRouter, BackgroundTasks, HTTPException
from typing import Dict, Any

# 아까 만든 웹소켓 매니저 (경로는 실제 프로젝트 구조에 맞게 수정)
from core.socket_manager import manager 

# TODO: 실제 에이전트 실행 함수 임포트 (예시)
# from services.agent_service import run_architecture_agent 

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
    백그라운드에서 돌아가는 실제 AI 분석 (sLLM, RAG) 로직
    """
    try:
        # TODO: 여기에 기존에 만들어두신 Agent 실행 코드를 연결하세요.
        # 예: result = await run_architecture_agent(cad_data)
        
        # 임시 가짜 결과 데이터 (나중에 실제 ReviewResult 객체로 교체)
        mock_result = {
            "annotated_entities": [
                {
                    "handle": cad_data["entities"][0]["handle"], # 첫 번째 객체를 위반으로 가정
                    "violation": {"id": "V001", "description": "외벽 이격거리 미달"}
                }
            ]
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