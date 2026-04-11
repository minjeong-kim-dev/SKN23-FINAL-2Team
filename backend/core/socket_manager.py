"""
File    : backend/core/socket_manager.py
Author  : 김지우
Create  : 2026-04-11
Description : 통신 허브 구축 (FAST API)

Modification History :
    - 2026-04-11 (김지우) : C#과 리액트를 구분해서 관리하는 connectionManger 생성
"""
from fastapi import WebSocket
from typing import Dict, List

class ConnectionManager:
    def __init__(self):
        # 접속된 클라이언트를 그룹별로 관리
        self.active_connections: Dict[str, List[WebSocket]] = {
            "cad": [], # AutoCAD 플러그인들
            "ui": []   # 리액트 웹 화면들
        }

    async def connect(self, websocket: WebSocket, client_type: str):
        await websocket.accept()
        if client_type in self.active_connections:
            self.active_connections[client_type].append(websocket)

    def disconnect(self, websocket: WebSocket, client_type: str):
        if client_type in self.active_connections:
            self.active_connections[client_type].remove(websocket)

    async def send_to_group(self, message: dict, client_type: str):
        # 특정 그룹(예: cad) 전체에 메시지 전송
        for connection in self.active_connections.get(client_type, []):
            await connection.send_json(message)

manager = ConnectionManager()