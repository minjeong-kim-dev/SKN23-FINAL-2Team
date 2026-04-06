"""
File    : backend/app.py
Author  : 김지우
Create  : 2026-04-06
Description :

Modification History :
    - 2026-04-06 (김지우) : 초기 구조 생성
"""
from fastapi import FastAPI
from backend.api.routers import document_api
from mcp_server.server import mcp

app = FastAPI()

# 1. 일반 클라이언트(오토캐드 C#)용 REST API 라우터 등록
app.include_router(document_api.router, prefix="/api/v1/docs", tags=["documents"])

# 2. LLM 에이전트 통신용 MCP 서버 엔드포인트 등록 (주로 SSE 방식 사용)
# app.mount("/mcp", mcp.asgi_app) 형태이거나 별도 SSE 라우터 추가