"""
File    : backend/app.py
Author  : 김지우
Create  : 2026-04-06
Description : FastAPI 앱 생성 및 API 라우터 등록

Modification History :
    - 2026-04-06 (김지우) : 초기 구조 생성
    - 2026-04-08 (양창일) : 라우터 등록 구조 및 주석 정리
    - 2026-04-08 (김민정) : health_api 추가
    - 2026-04-13 (김다빈) : WebSocket 릴레이 구현, import 정리
    - 2026-04-13 (양창일) : session_api 등록 및 머지 충돌 정리
"""
import json
from contextlib import asynccontextmanager
from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware

from backend.api.routers import agent_api, document_api, health_api, cad_interop, session_api
from backend.core.socket_manager import manager
from backend.workers.scheduler import setup_scheduler

@asynccontextmanager
async def lifespan(app: FastAPI):
    sc = setup_scheduler()
    sc.start()
    yield
    sc.shutdown()


app = FastAPI(title="AutoCAD sLLM Agent API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API 라우터 등록
app.include_router(document_api.router, prefix="/api/v1/documents", tags=["documents"])
app.include_router(agent_api.router, prefix="/api/v1", tags=["agents"])
app.include_router(session_api.router, prefix="/api/v1", tags=["sessions"])  # 세션 API 추가됨
app.include_router(health_api.router, prefix="/api/v1", tags=["health"])
app.include_router(cad_interop.router, prefix="/api/v1/cad", tags=["cad"])


# WebSocket 허브: C#(cad) ↔ Backend ↔ React(ui)
@app.websocket("/ws/{client_type}")
async def websocket_endpoint(websocket: WebSocket, client_type: str):
    # client_type: "cad" (C# 플러그인) 또는 "ui" (React 외부 테스트용)
    await manager.connect(websocket, client_type)
    try:
        while True:
            data = await websocket.receive_text()
            try:
                msg = json.loads(data)
                action = msg.get("action", "")

                # React(ui) → C#(cad) 릴레이
                if client_type == "ui" and action in (
                    "EXTRACT_DATA", "APPROVE_FIX", "REJECT_FIX", "ZOOM_TO_ENTITY"
                ):
                    await manager.send_to_group(msg, "cad")

                # C#(cad) → React(ui) 릴레이 (외부 React 테스트용)
                elif client_type == "cad" and action in (
                    "CAD_DATA_EXTRACTED", "SET_THEME", "OPEN_AGENT"
                ):
                    await manager.send_to_group(msg, "ui")

            except json.JSONDecodeError:
                pass
    except Exception:
        manager.disconnect(websocket, client_type)