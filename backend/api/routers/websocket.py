"""
File    : backend/api/routers/websocket.py
Author  : 김지우
Description : CAD ↔ Backend(Agent) ↔ UI 실시간 연동 및 도메인 에이전트 실행

Modification History :
    - 2026-04-17 (김지우) : 도메인별(electric/sub/...) DrawingAgent 경로 수정
    - 2026-04-17 (김지우) : AgentService 스트리밍 연동 및 Redis 기반 도면 데이터 로드 아키텍처 반영
"""

import json
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from backend.core.socket_manager import manager
from backend.services.agent_service import AgentService
from backend.services.cad_service import cad_service

# 도메인별 명령어 변환기 임포트
from backend.services.agents.electric.sub.drawing import DrawingAgent as ElectricDrawingAgent

router = APIRouter()
agent_service = AgentService()

@router.websocket("/ws/{client_type}")
async def websocket_endpoint(websocket: WebSocket, client_type: str):
    await manager.connect(websocket, client_type)
    
    try:
        while True:
            data = await websocket.receive_json()
            action = data.get("action", "")
            domain = data.get("domain", "elec")
            session_id = data.get("session_id") # React가 보내준 세션 ID

            # 1. 도면 분석 요청 처리 (사용자가 UI에서 버튼 클릭 시)
            if action == "REQUEST_REVIEW":
                if not session_id:
                    await manager.send_to_group({"action": "ERROR", "message": "session_id가 없습니다."}, "ui")
                    continue

                await manager.send_to_group({"action": "REVIEW_PROGRESS", "status": "START", "domain": domain}, "ui")
                
                # A. Redis에서 도면 데이터 꺼내오기 (UI에서 무거운 데이터 핑퐁 금지)
                cache_key = f"drawing:{session_id}"
                cad_data_json = await cad_service.redis.get(cache_key)
                
                if not cad_data_json:
                    await manager.send_to_group({"action": "ERROR", "message": "캐시된 도면 데이터가 없거나 만료되었습니다."}, "ui")
                    continue
                    
                drawing_data = json.loads(cad_data_json)

                # B. AgentService 실행을 위한 Payload 구성
                initial_state = {
                    "messages": [],
                    "retry_count": 0,
                    "session_meta": {"session_id": session_id}
                }
                payload = {
                    "drawing_data": drawing_data,
                    "user_request": data.get("user_request", "법규 검토를 수행해줘")
                }

                # C. AgentService를 통한 스트리밍 실행 (중앙 통제)
                async for event in agent_service.run_stream(domain, initial_state, payload):
                    if event["status"] == "progress":
                        await manager.send_to_group({
                            "action": "REVIEW_PROGRESS",
                            "node": event["node"],
                            "step": event["step"]
                        }, "ui")
                    
                    elif event["status"] == "complete":
                        final_state = event["final_state"]
                        review_result = final_state.get("review_result", {})
                        pending_fixes = final_state.get("pending_fixes", [])

                        # D. 도메인별 Translator 처리 (C# 명령어로 변환)
                        cad_commands = "{}"
                        if domain == "elec":
                            translator = ElectricDrawingAgent()
                            cad_commands = translator.generate_command(pending_fixes)

                        # E. 검토 완료: UI에는 리포트를, CAD에는 수정 명령을 전송
                        await manager.send_to_group({
                            "action": "REVIEW_COMPLETED",
                            "result": review_result,
                            "fixes": pending_fixes
                        }, "ui")

                        await manager.send_to_group({
                            "action": "APPLY_FIX_COMMANDS",
                            "commands": json.loads(cad_commands)
                        }, "cad")

            # 2. 기존 릴레이 로직 (UI ↔ CAD)
            elif client_type == "ui" and action in ("APPROVE_FIX", "REJECT_FIX", "ZOOM_TO_ENTITY"):
                await manager.send_to_group(data, "cad")

            elif client_type == "cad" and action in ("CAD_DATA_EXTRACTED", "HEARTBEAT"):
                await manager.send_to_group(data, "ui")

    except WebSocketDisconnect:
        manager.disconnect(websocket, client_type)
    except Exception as e:
        print(f"WebSocket Error: {e}")
        manager.disconnect(websocket, client_type)