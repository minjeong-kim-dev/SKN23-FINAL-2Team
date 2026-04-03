"""
File : mcp_server/tools/rag_tools.py
Author : 송주엽
Create : 2026-04-03
Description : RAG 검색 MCP 툴 (DB-03, DB-05)

담당 : 송주엽
"""

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()


class RagSearchRequest(BaseModel):
    query: str
    domain: str     # 전기 / 배관 / 건축 / 소방
    top_k: int = 5
    session_id: str | None = None  # 세션 단위 시방서 우선 검색 (DOC-05)


class RagSearchResponse(BaseModel):
    chunks: list[dict]   # [{ "content": str, "source": str, "score": float }]


@router.post("/search", response_model=RagSearchResponse)
async def rag_search(body: RagSearchRequest):
    """
    pgvector에서 유사 규정 청크를 검색한다.

    우선순위 (DOC-05):
      1. 세션 단위 시방서(파란색) — In-Memory
      2. 규정 DB (pgvector)

    TODO(송주엽): pgvector + 세션 FAISS 통합 검색 구현
    """
    return RagSearchResponse(chunks=[])
