"""
File    : backend/api/schemas/session.py
Author  : 양창일
Create  : 2026-04-13
Description : chat session 생성 및 조회 요청 응답 스키마

Modification History :
    - 2026-04-13 (양창일) : 초기 구조 생성
    - 2026-04-14 (양창일) : device_id 를 UUID 형식으로 검증하도록 수정
    - 2026-04-15 (양창일) : summary_text recent_chat 응답 필드로 변경
"""

from uuid import UUID

from pydantic import BaseModel

from backend.api.schemas.agent import AgentDomain


class SessionCreateRequest(BaseModel):
    device_id: UUID
    domain_type: AgentDomain
    session_title: str


class SessionResponse(BaseModel):
    session_id: str
    device_id: str
    domain_type: AgentDomain
    session_title: str
    summary_text: str
    recent_chat: str
