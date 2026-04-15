"""
File    : backend/core/socket_manager.py
Author  : 김지우
Create  : 2026-04-11
Description : 통신 허브 구축 (FAST API)

Modification History :
    - 2026-04-11 (김지우) : C#과 리액트를 구분해서 관리하는 connectionManger 생성
    - 2026-04-15 (김지우) : 코드 보완 (연결 끊긴 소켓 처리하는 예외 로직)
"""
from fastapi import WebSocket
from typing import Dict, List

class ConnectionManager:
    def __init__(self):
        self.active_connections: Dict[str, List[WebSocket]] = {
            "cad": [],
            "ui": []
        }

    async def connect(self, websocket: WebSocket, client_type: str):
        await websocket.accept()
        if client_type in self.active_connections:
            self.active_connections[client_type].append(websocket)

    def disconnect(self, websocket: WebSocket, client_type: str):
        if client_type in self.active_connections:
            if websocket in self.active_connections[client_type]:
                self.active_connections[client_type].remove(websocket)

    async def send_to_group(self, message: dict, client_type: str):
        # 메시지 전송 실패 시 리스트에서 자동 제거하여 메모리 누수 방지
        for connection in self.active_connections.get(client_type, []):
            try:
                await connection.send_json(message)
            except Exception:
                self.disconnect(connection, client_type)

manager = ConnectionManager()