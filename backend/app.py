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
    - 2026-04-15 (김지우) : WebSocket 라우터 등록
    - 2026-04-17 (김지우) : redis 서버 연결 확인 테스트 코드 추가
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api.routers import (
    agent_api, document_api, health_api, 
    cad_interop, session_api, websocket,
    license_api
)
from backend.workers.scheduler import setup_scheduler
from backend.core.database import engine
from sqlalchemy import text

import warnings
warnings.filterwarnings("ignore", category=FutureWarning)


async def _run_migrations():
    """앱 시작 시 필요한 DB 스키마 패치를 적용합니다."""
    try:
        async with engine.begin() as conn:
            # chat_sessions.device_id NOT NULL 제약 해제
            await conn.execute(text(
                "ALTER TABLE chat_sessions ALTER COLUMN device_id DROP NOT NULL"
            ))
    except Exception:
        pass  # 이미 nullable이거나 컬럼이 없는 경우 무시


@asynccontextmanager
async def lifespan(app: FastAPI):
    await _run_migrations()
    sc = setup_scheduler()
    sc.start()
    yield
    sc.shutdown()

app = FastAPI(title="AutoCAD sLLM Agent API", lifespan=lifespan)

# CORS 설정
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 1. REST API 라우터 등록
app.include_router(document_api.router, prefix="/api/v1/documents", tags=["documents"])
app.include_router(agent_api.router, prefix="/api/v1", tags=["agents"])
app.include_router(session_api.router, prefix="/api/v1", tags=["sessions"])
app.include_router(health_api.router, prefix="/api/v1", tags=["health"])
app.include_router(cad_interop.router, prefix="/api/v1/cad", tags=["cad"])
app.include_router(license_api.router, prefix="/api/v1/licenses", tags=["licenses"])

# 2. WebSocket 라우터 등록 (prefix 없이 직접 연결)
app.include_router(websocket.router)


# Redis 와 연결 잘되었는지 테스트 코드 (삭제해두댐 ~)
import redis

try:
    r = redis.Redis(host='localhost', port=6379, db=0)
    if r.ping():
        print("Redis 서버 연결 성공하심 ㅊㅊ")
except Exception as e:
    print(f"Redis 연결 실패 따잇 : {e}")