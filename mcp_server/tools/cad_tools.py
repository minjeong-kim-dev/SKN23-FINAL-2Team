"""
File : mcp_server/tools/cad_tools.py
Author : 양창일
Create : 2026-04-03
Description : CAD 데이터 처리 MCP 툴 (EXT-01, EXT-02)

담당 : 양창일 (EXT-01: DWG 파일 감지)
       김지우 (EXT-02: 도면 요소 추출 — C# 플러그인에서 JSON 전달)
"""

from fastapi import APIRouter
from pydantic import BaseModel
from typing import Any

router = APIRouter()


class CadExtractRequest(BaseModel):
    session_id: str
    cad_json: dict[str, Any]   # C# WebViewMessageHandler가 추출하여 전달한 JSON


class CadExtractResponse(BaseModel):
    session_id: str
    entity_count: int
    layers: list[str]
    summary: str


@router.post("/extract", response_model=CadExtractResponse)
async def extract_cad_data(body: CadExtractRequest):
    """
    C# 플러그인에서 추출한 CAD JSON을 파싱하여 구조화된 정보를 반환한다.

    CAD JSON 구조 (EXT-02 기준):
    {
      "layers": [...],
      "entities": [
        {"type": "LINE|ARC|CIRCLE|POLYLINE|BLOCK|MTEXT|DIMENSION", "layer": "...", ...}
      ]
    }

    TODO(양창일/김지우): 엔티티 파싱 로직 구현
    """
    layers = list(body.cad_json.get("layers", []))
    entities = body.cad_json.get("entities", [])
    return CadExtractResponse(
        session_id=body.session_id,
        entity_count=len(entities),
        layers=layers,
        summary=f"레이어 {len(layers)}개, 엔티티 {len(entities)}개 감지됨",
    )
