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
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# 기존 라우터 임포트
from backend.api.routers import agent_api, document_api, health_api
from api.routers import cad_interop 
from core.socket_manager import manager

# 스케줄러 임포트
from backend.workers.scheduler import setup_scheduler

@asynccontextmanager
async def lifespan(app: FastAPI):
    # 앱 시작 시 스케줄러 가동
    sc = setup_scheduler()
    sc.start()
    yield
    # 앱 종료 시 스케줄러 정지
    sc.shutdown()

# lifespan을 FastAPI 인스턴스에 등록
app = FastAPI(title="AutoCAD sLLM Agent API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(document_api.router, prefix="/api/v1/documents", tags=["documents"])
app.include_router(agent_api.router, prefix="/api/v1", tags=["agents"])
app.include_router(cad_interop.router, prefix="/api/v1/cad", tags=["cad"])
app.include_router(health_api.router, prefix="/api/v1", tags=["health"])

@app.websocket("/ws/{client_type}")
async def websocket_endpoint(websocket: FastAPI.WebSocket, client_type: str):
    await manager.connect(websocket, client_type)
    try:
        while True:
            data = await websocket.receive_text()
            # TODO: APPROVE_FIX 처리 로직 구현 예정
    except Exception:
        manager.disconnect(websocket, client_type)