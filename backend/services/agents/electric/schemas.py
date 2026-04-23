"""
File    : backend/services/agents/electric/schemas.py
Author  : 김지우
Description : 대화형 에이전트를 위한 상태(State) 스키마 (Messages 포함)
"""
from enum import Enum
from typing import Any, Dict, List, Optional, Annotated
from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
import operator
from langchain_core.messages import AnyMessage

class WorkflowPhase(str, Enum):
    INIT = "INIT"
    ANALYZING = "ANALYZING"
    MAPPED = "MAPPED"
    RETRIEVED = "RETRIEVED"
    INTERPRETED = "INTERPRETED"
    EVALUATED = "EVALUATED"
    PLANNED = "PLANNED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    SOLVED = "SOLVED"
    COMPLETED = "COMPLETED"

class ElectricViolationType(str, Enum):
    VOLTAGE_DROP_ERROR = "voltage_drop_error"
    CABLE_AMPACITY_ERROR = "cable_ampacity_error"
    COLOR_MISMATCH_ERROR = "color_mismatch_error" # 사용자 질의 대응용 추가
    GENERAL_ERROR = "general_error"

class ElectricRevisionAction(str, Enum):
    CHANGE_CABLE_SIZE = "change_cable_size"
    CHANGE_COLOR = "change_color"
    UPDATE_ATTRIBUTE = "update_attribute"

class RuleViolation(BaseModel):
    target_handle: str
    violation_type: ElectricViolationType
    description: str
    proposed_fix: str

class ActionCommand(BaseModel):
    command_type: ElectricRevisionAction
    target_handle: str
    parameters: Dict[str, Any]


class AuditLogEntry(BaseModel):
    """전기 에이전트 감사 로그 한 건 (audit_logger.SystemAuditLogger)."""
    timestamp: str
    phase: str
    action: str
    details: str


# ✨ 핵심: 대화 기록(messages)을 누적하기 위한 Annotated 추가
class ElectricAgentState(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    session_id: str
    org_id: str
    device_id: str
    current_phase: WorkflowPhase = WorkflowPhase.INIT

    # LangGraph 대화 기록 (Reducer를 통해 배열에 계속 추가됨)
    messages: Annotated[List[AnyMessage], operator.add] = Field(default_factory=list)

    # S3 데이터 경로 및 CAD 상태
    raw_drawing_data_path: Optional[str] = None
    active_object_ids: List[str] = Field(default_factory=list)

    # 전기 review 그래프(electric_review_node) 페이로드
    user_query: Optional[str] = None
    chat_history: List[Dict[str, Any]] = Field(default_factory=list)
    mapped_entities: List[Any] = Field(default_factory=list)
    retrieved_docs: List[Dict[str, Any]] = Field(default_factory=list)
    interpreted_rules: List[Any] = Field(default_factory=list)
    proposed_fixes: List[Dict[str, Any]] = Field(default_factory=list)

    violations: List[RuleViolation] = Field(default_factory=list)
    proposed_actions: List[ActionCommand] = Field(default_factory=list)
    audit_logs: List[AuditLogEntry] = Field(default_factory=list)