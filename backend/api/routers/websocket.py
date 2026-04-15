"""
File    : backend/api/routers/websocket.py
Author  : 김지우
Description : C#(cad) ↔ Backend ↔ React(ui) 실시간 메시지 릴레이
"""
import json
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from backend.core.socket_manager import manager

router = APIRouter()

@router.websocket("/ws/{client_type}")
async def websocket_endpoint(websocket: WebSocket, client_type: str):
    # client_type: "cad" (AutoCAD) 또는 "ui" (React)
    await manager.connect(websocket, client_type)
    
    try:
        while True:
            # receive_text 대신 receive_json을 쓰면 파싱이 더 편합니다
            data = await websocket.receive_json()
            action = data.get("action", "")

            # 1. UI(React) → CAD(C#) 릴레이
            # 사용자가 버튼을 눌러 제어 명령을 내리는 경우
            if client_type == "ui" and action in (
                "EXTRACT_DATA", "APPROVE_FIX", "REJECT_FIX", "ZOOM_TO_ENTITY"
            ):
                await manager.send_to_group(data, "cad")

            # 2. CAD(C#) → UI(React) 릴레이
            # 캐드 상태 변화나 추출 완료 알림을 화면에 띄우는 경우
            elif client_type == "cad" and action in (
                "CAD_DATA_EXTRACTED", "SET_THEME", "OPEN_AGENT", "HEARTBEAT"
            ):
                await manager.send_to_group(data, "ui")
            
            # 3. (추가) Backend에서 생성된 분석 결과 전달 테스트용
            # 만약 소켓으로 직접 결과를 쏴야 할 경우
            elif action == "PING":
                await websocket.send_json({"action": "PONG"})

    except WebSocketDisconnect:
        manager.disconnect(websocket, client_type)
    except Exception as e:
        print(f"WebSocket Error: {e}")
        manager.disconnect(websocket, client_type)