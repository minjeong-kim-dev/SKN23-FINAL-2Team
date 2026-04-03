"""
File : backend/api/schemas/chat.py
Author : 양창일
Create : 2026-04-03
Description : 채팅 API 요청/응답 스키마
"""

from pydantic import BaseModel
from typing import Any
import uuid


class ChatRequest(BaseModel):
    session_id: uuid.UUID
    agent_type: str        # 전기 / 배관 / 건축 / 소방 / 범용QC / 자유질의
    message: str
    cad_data: dict[str, Any] | None = None   # C#에서 추출한 CAD JSON


class ChatResponse(BaseModel):
    session_id: uuid.UUID
    reply: str
    violations: list[dict] = []    # [{ code, description, element_id, severity }]
    sources: list[str] = []        # RAG에서 참조한 규정 출처
