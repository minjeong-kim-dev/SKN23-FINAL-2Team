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

            # 1. 도면 분석 요청 (기존 로직)
            if action == "REQUEST_REVIEW":
                # ... 기존 분석 코드 ...
                pass

            # 2. [추가] 일반 채팅 메시지 처리
            elif action == "USER_CHAT":
                payload = data.get("payload", {})
                user_text = payload.get("text", "")
                
                print(f"💬 [Chat] {user_text}")

                # 에이전트 답변 나옴
                ai_response = await agent_service.chat(domain, session_id, user_text)
                
                # 나온 진짜 답변을 리액트로 전송!
                await manager.send_to_group({
                    "action": "CHAT_RESPONSE",
                    "message": ai_response
                }, "ui")

            # 3. UI ↔ CAD 릴레이 (기존 로직)
            elif client_type == "ui" and action in ("APPROVE_FIX", "REJECT_FIX", "ZOOM_TO_ENTITY"):
                await manager.send_to_group(data, "cad")
                
            elif client_type == "cad" and action in ("CAD_DATA_EXTRACTED", "HEARTBEAT"):
                await manager.send_to_group(data, "ui")

    except WebSocketDisconnect:
        manager.disconnect(websocket, client_type)
    except Exception as e:
        print(f"WebSocket Error: {e}")
        manager.disconnect(websocket, client_type)