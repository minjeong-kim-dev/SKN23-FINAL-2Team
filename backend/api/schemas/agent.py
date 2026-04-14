"""
File    : backend/api/schemas/agent.py
Author  : 양창일
Create  : 2026-04-07
Description : agent 실행 요청 및 응답 데이터 스키마

Modification History :
    - 2026-04-07 (양창일) : 초기 구조 생성
    - 2026-04-08 (양창일) : 고정 도메인 타입 및 응답 스키마 추가
    - 2026-04-13 (양창일) : session_id 및 상태 응답 필드 추가
    - 2026-04-13 (양창일) : 화면 표시용 review 결과 응답 필드 추가
    - 2026-04-13 (양창일) : retrieved_laws 세션 업데이트 스키마 추가
"""

from typing import Any, Literal

from pydantic import BaseModel

AgentDomain = Literal["arch", "elec", "fire", "pipe"]
AGENT_DOMAINS: tuple[AgentDomain, ...] = ("arch", "elec", "fire", "pipe")


class AgentExecuteRequest(BaseModel):
    session_id: str
    domain: AgentDomain
    payload: dict[str, Any]


class PendingFixResponse(BaseModel):
    fix_id: str
    equipment_id: str
    violation_type: str
    action: str
    description: str


class AgentViolationResponse(BaseModel):
    object_id: str
    violation_type: str
    reason: str
    legal_reference: str
    suggestion: str
    current_value: str
    required_value: str


class AgentReviewResultResponse(BaseModel):
    is_violation: bool
    violations: list[AgentViolationResponse]
    suggestions: list[str]
    referenced_laws: list[str]
    final_message: str


class AgentExecuteData(BaseModel):
    session_id: str
    domain: AgentDomain
    current_step: str
    active_object_ids: list[str]
    referenced_laws: list[str]
    review_result: AgentReviewResultResponse
    pending_fixes: list[PendingFixResponse]
    received_payload: dict[str, Any]


class AgentExecuteResponse(BaseModel):
    status: str
    message: str
    data: AgentExecuteData


class AgentFixesConfirmRequest(BaseModel):
    session_id: str
    selected_fix_ids: list[str]


class AgentFixesConfirmResponse(BaseModel):
    status: str
    session_id: str
    selected_count: int
    pending_fixes: list[PendingFixResponse]


class AgentLawContextRequest(BaseModel):
    session_id: str
    retrieved_laws: list[dict[str, Any]]


class AgentLawContextResponse(BaseModel):
    status: str
    message: str
    session_id: str
    current_step: str
    referenced_laws: list[str]
