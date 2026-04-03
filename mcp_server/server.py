"""
File : mcp_server/server.py
Author : 양창일
Create : 2026-04-03
Description : MCP 서버 진입점 (AI-02, INF-06)
              FastAPI 기반으로 MCP 툴을 HTTP 엔드포인트로 노출한다.

담당 : 양창일
WBS : AI-02 (2026-04-16 ~ 04-17), INF-06 (2026-04-09 ~ 04-13)
"""

from fastapi import FastAPI
from mcp_server.tools.cad_tools import router as cad_router
from mcp_server.tools.rag_tools import router as rag_router
from mcp_server.tools.regulation_tools import router as reg_router

app = FastAPI(title="CAD-SLLM MCP Server", version="0.1.0")

app.include_router(cad_router, prefix="/tools/cad", tags=["cad"])
app.include_router(rag_router, prefix="/tools/rag", tags=["rag"])
app.include_router(reg_router, prefix="/tools/regulation", tags=["regulation"])


@app.get("/health")
async def health():
    return {"status": "ok"}
