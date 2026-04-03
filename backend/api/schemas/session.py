"""
File : backend/api/schemas/session.py
Author : 송주엽
Create : 2026-04-03
Description : 세션 API 스키마
"""

from pydantic import BaseModel
from typing import Any
import uuid
from datetime import datetime


class SessionCreate(BaseModel):
    agent_type: str
    dwg_filename: str | None = None


class SessionResponse(BaseModel):
    id: uuid.UUID
    agent_type: str
    status: str
    dwg_filename: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class SessionResult(BaseModel):
    session_id: uuid.UUID
    violations: list[dict[str, Any]]
    summary: str
    report_url: str | None = None
