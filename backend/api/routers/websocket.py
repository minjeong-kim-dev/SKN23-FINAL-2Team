"""
File    : backend/api/routers/websocket.py
Author  : 김지우
Description : 4대 도메인(전기, 배관, 건축, 소방) 통합 Dispatcher 및 실시간 연동

Modification History :
    - 2026-04-17 (김지우) : 4개 도메인 Translator(DrawingAgent/ActionAgent) 통합 매핑 및 연동
"""

import json
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from backend.core.socket_manager import manager
from backend.services.agent_service import AgentService
from backend.services.cad_service import cad_service

# --- [1] 도메인별 명령어 변환기 임포트 ---
from backend.services.agents.electric.sub.drawing import DrawingAgent as ElectricDrawingAgent
from backend.services.agents.piping.sub.action import ActionAgent as PipingActionAgent
from backend.services.agents.architecture.sub.action import ActionAgent as ArchActionAgent
from backend.services.agents.fire.sub.action import ActionAgent as FireActionAgent

router = APIRouter()
agent_service = AgentService()

# --- [2] 도메인별 Translator 매핑 딕셔너리 ---
TRANSLATORS = {
    "elec": ElectricDrawingAgent,
    "pipe": PipingActionAgent,
    "arch": ArchActionAgent,
    "fire": FireActionAgent
}

@router.websocket("/ws/{client_type}")
async def websocket_endpoint(websocket: WebSocket, client_type: str):
    await manager.connect(websocket, client_type)
    
    try:
        while True:
            data = await websocket.receive_json()
            action = data.get("action", "")
            domain = data.get("domain", "elec")
            session_id = data.get("session_id")

            if action == "REQUEST_REVIEW":
                if not session_id:
                    await manager.send_to_group({"action": "ERROR", "message": "session_id 누락"}, "ui")
                    continue

                await manager.send_to_group({"action": "REVIEW_PROGRESS", "status": "START", "domain": domain}, "ui")
                
                # Redis에서 도면 데이터 로드
                cache_key = f"drawing:{session_id}"
                cad_data_json = await cad_service.redis.get(cache_key)
                if not cad_data_json:
                    await manager.send_to_group({"action": "ERROR", "message": "캐시 데이터 만료"}, "ui")
                    continue
                drawing_data = json.loads(cad_data_json)

                # AgentService 실행 준비
                initial_state = {"messages": [], "retry_count": 0, "session_meta": {"session_id": session_id}}
                payload = {"drawing_data": drawing_data, "user_request": data.get("user_request", "검토 수행")}

                # AgentService 스트리밍 실행
                async for event in agent_service.run_stream(domain, initial_state, payload):
                    if event["status"] == "progress":
                        await manager.send_to_group({
                            "action": "REVIEW_PROGRESS", "node": event["node"], "step": event["step"]
                        }, "ui")
                    
                    elif event["status"] == "complete":
                        final_state = event["final_state"]
                        pending_fixes = final_state.get("pending_fixes", [])

                        # --- [3] 핵심: 도메인에 맞는 변환기 자동 선택 및 실행 ---
                        # 만약 알 수 없는 도메인이 들어오면 기본값으로 전기를 사용합니다. (여기 수정할 예정. 일단 테스트용 확인 후)
                        translator_cls = TRANSLATORS.get(domain, ElectricDrawingAgent)
                        translator = translator_cls()
                        
                        # 파이썬은 위치 인자로 값을 넘기므로, 내부 변수명이 pending_fixes든 modifications든 정상 작동합니다.
                        cad_commands = translator.generate_command(pending_fixes)

                        await manager.send_to_group({
                            "action": "REVIEW_COMPLETED",
                            "result": final_state.get("review_result", {}),
                            "fixes": pending_fixes
                        }, "ui")

                        await manager.send_to_group({
                            "action": "APPLY_FIX_COMMANDS",
                            "commands": json.loads(cad_commands)
                        }, "cad")

            # UI ↔ CAD 릴레이 로직
            elif client_type == "ui" and action in ("APPROVE_FIX", "REJECT_FIX", "ZOOM_TO_ENTITY"):
                await manager.send_to_group(data, "cad")
            elif client_type == "cad" and action in ("CAD_DATA_EXTRACTED", "HEARTBEAT"):
                await manager.send_to_group(data, "ui")

    except WebSocketDisconnect:
        manager.disconnect(websocket, client_type)
    except Exception as e:
        print(f"WebSocket Error: {e}")
        manager.disconnect(websocket, client_type)