"""
File : backend/app.py
Author : 양창일 (PM)
Create : 2026-04-03
Description : FastAPI 메인 진입점 — 라우터 등록, CORS, DB 초기화

Modification History :
- 2026-04-03 (양창일) : 초기 구조 생성
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from backend.core.config import settings
from backend.core.database import init_db
from backend.api.routes import chat, documents, sessions, reports, auth


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield


app = FastAPI(
    title="CAD-SLLM Agent API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router,      prefix="/api/v1", tags=["auth"])
app.include_router(chat.router,      prefix="/api/v1", tags=["chat"])
app.include_router(documents.router, prefix="/api/v1", tags=["documents"])
app.include_router(sessions.router,  prefix="/api/v1", tags=["sessions"])
app.include_router(reports.router,   prefix="/api/v1", tags=["reports"])


@app.get("/health")
async def health():
    return {"status": "ok"}
