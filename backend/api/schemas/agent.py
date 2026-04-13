"""
File    : backend/api/schemas/agent.py
Author  : 양창일
Create  : 2026-04-07
Description : agent 실행 요청 및 응답 데이터 스키마

Modification History :
    - 2026-04-07 (양창일) : 초기 구조 생성
    - 2026-04-08 (양창일) : 고정 도메인 타입 및 응답 스키마 추가
"""

from typing import Any, Literal

from pydantic import BaseModel

AgentDomain = Literal["arch", "elec", "fire", "pipe"]
AGENT_DOMAINS: tuple[AgentDomain, ...] = ("arch", "elec", "fire", "pipe")


class AgentExecuteRequest(BaseModel):
    domain: AgentDomain
    payload: dict[str, Any]


class AgentExecuteData(BaseModel):
    domain: AgentDomain
    received_payload: dict[str, Any]


class AgentExecuteResponse(BaseModel):
    status: str
    message: str
    data: AgentExecuteData
