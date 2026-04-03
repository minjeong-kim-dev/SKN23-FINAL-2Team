"""
File    : backend/app.py
Author  : 양창일 (PM)
WBS     : API-01 진입점
Create  : 2026-04-03
Description :
    FastAPI 메인 진입점.
    - 라우터 등록: auth, chat, documents, sessions, reports, health
    - 미들웨어 등록: CORS, ApiKeyMiddleware (API-06)
    - 앱 시작 시 DB 테이블 초기화 (init_db)

Modification History :
    - 2026-04-03 (양창일) : 초기 구조 생성
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from backend.core.config import settings
from backend.core.database import init_db
from backend.core.middleware import ApiKeyMiddleware
from backend.api.routes import chat, documents, sessions, reports, auth, health


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield


app = FastAPI(
    title="CAD-SLLM Agent API",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS (React dev server 허용)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API 키 검증 미들웨어 — 모든 /api/v1/* 요청에 적용 (API-06, 담당: 김다빈)
app.add_middleware(ApiKeyMiddleware)

# 라우터
app.include_router(health.router,    prefix="/api/v1", tags=["health"])
app.include_router(auth.router,      prefix="/api/v1", tags=["auth"])
app.include_router(chat.router,      prefix="/api/v1", tags=["chat"])
app.include_router(documents.router, prefix="/api/v1", tags=["documents"])
app.include_router(sessions.router,  prefix="/api/v1", tags=["sessions"])
app.include_router(reports.router,   prefix="/api/v1", tags=["reports"])
