"""
File    : backend/services/graph/state.py
Author  : 양창일
Create  : 2026-04-13
Description : AutoCAD 도면 법규 검토 AI 에이전트를 위한 LangGraph 상태 정의

Modification History :
    - 2026-04-13 (양창일) : AgentState TypedDict 초기 구조 작성
    - 2026-04-15 (양창일) : summary_text recent_chat 기반 텍스트 메모리 필드 추가
"""

from typing import Literal, NotRequired, TypedDict

CurrentStep = Literal[
    "request_received",
    "drawing_parsed",
    "laws_retrieved",
    "cross_checked",
    "review_completed",
    "query_completed",
    "pending_fix_review",
    "action_ready",
    "agent_completed",
    "error",
]

DomainType = Literal["arch", "elec", "fire", "pipe"]


class SessionMeta(TypedDict):
    session_id: str
    domain_type: DomainType
    session_title: str


class ChatMessageRef(TypedDict):
    message_id: str
    role: str
    content: str
    active_object_ids: list[str]
    tool_calls: list[str]


class LawReference(TypedDict):
    chunk_id: str
    document_id: str
    legal_reference: str
    snippet: str
    score: float
    source_type: str


class ViolationItem(TypedDict):
    object_id: str
    violation_type: str
    reason: str
    legal_reference: str
    suggestion: str
    current_value: str
    required_value: str


class ReviewResult(TypedDict):
    is_violation: bool
    violations: list[ViolationItem]
    suggestions: list[str]
    referenced_laws: list[str]
    final_message: str


class TurnSummary(TypedDict):
    turn_index: int
    user_intent: str
    reviewed_object_ids: list[str]
    retrieved_law_refs: list[str]
    violations_found: list[str]
    suggested_actions: list[str]
    step_after_turn: CurrentStep


class PendingFix(TypedDict):
    fix_id: str
    equipment_id: str          # piping/elec/fire: 설비 ID / arch: handle 값과 동일
    violation_type: str
    action: str
    description: str
    proposed_fix: dict
    handle: NotRequired[str]   # arch 전용: CAD 엔티티 handle (C# DrawingPatcher용)


class AgentState(TypedDict):
    session_meta: SessionMeta
    user_request: str
    drawing_data: dict
    retrieved_laws: list[LawReference]
    review_result: ReviewResult
    current_step: CurrentStep
    summary_text: str
    recent_chat: str
    combined_memory: str
    assistant_response: str
    recent_chat_history: list[ChatMessageRef]
    turn_summaries: list[TurnSummary]
    active_object_ids: list[str]
    recent_message_ids: list[str]
    session_extra: NotRequired[dict]
    runtime_meta: NotRequired[dict]
    pending_fixes: NotRequired[list[PendingFix]]
