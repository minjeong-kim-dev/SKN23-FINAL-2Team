"""
File    : backend/app.py
Author  : 김지우
Create  : 2026-04-06
Description : FastAPI 앱 생성 및 API 라우터 등록

Modification History :
    - 2026-04-06 (김지우) : 초기 구조 생성
    - 2026-04-08 (양창일) : 라우터 등록 구조 및 주석 정리
    - 2026-04-08 (김민정) : health_api 추가
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api.routers import agent_api, document_api, health_api

from api.routers import cad_interop  # 추가한 라우터 임포트
from core.socket_manager import manager # 소켓 매니저

app = FastAPI(title="AutoCAD sLLM Agent API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(document_api.router, prefix="/api/v1/documents", tags=["documents"])
app.include_router(agent_api.router, prefix="/api/v1", tags=["agents"])
<<<<<<< HEAD

# 1. REST API 라우터 등록
app.include_router(cad_interop.router, prefix="/api/v1/cad", tags=["cad"])

# 2. WebSocket 엔드포인트 개설 (C# 및 React 접속용)
@app.websocket("/ws/{client_type}")
async def websocket_endpoint(websocket: FastAPI.WebSocket, client_type: str):
    # client_type 은 "cad" 또는 "ui" 로 들어옵니다.
    await manager.connect(websocket, client_type)
    try:
        while True:
            # 클라이언트(React 등)가 보내는 메시지 수신 대기
            data = await websocket.receive_text()
            
            # TODO: React에서 "APPROVE_FIX" (수정 승인) 버튼을 눌렀을 때의 처리 로직
            # 받은 data를 파싱해서 manager.send_to_group(..., "cad")로 C#에 넘겨줍니다.
            
    except Exception:
        manager.disconnect(websocket, client_type)
=======
app.include_router(health_api.router, prefix="/api/v1", tags=["health"])
>>>>>>> cb818660b8242d16d70c79ea6ca88db239cd7372
