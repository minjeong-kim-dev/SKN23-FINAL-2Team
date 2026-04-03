"""
File : mcp_server/tools/regulation_tools.py
Author : 송주엽
Create : 2026-04-03
Description : 규정 코드 검색 MCP 툴 (DB-02)

담당 : 송주엽
"""

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()


class RegLookupRequest(BaseModel):
    code: str        # e.g. "KEC-200"
    domain: str


class RegLookupResponse(BaseModel):
    code: str
    title: str
    content: str
    source: str


@router.post("/lookup", response_model=RegLookupResponse)
async def lookup_regulation(body: RegLookupRequest):
    """
    규정 코드로 상세 내용 조회.
    TODO(송주엽): DB 조회 구현
    """
    raise NotImplementedError("regulation lookup — TODO(송주엽)")
