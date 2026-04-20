"""
File    : backend/services/agents/electric/audit_logger.py
Author  : 김지우
Create  : 2026-04-20
Description : 전기 에이전트의 판단 근거, 위반 내역, 수정 제안, 사용자 승인(HITL) 이력을 추적하는 감사(Audit) 로거
"""

import logging
from typing import Any, Dict
from backend.services.agents.electric.schemas import ElectricAgentState, AuditLogEntry, WorkflowPhase

# B2B 환경에서는 감사 로그를 일반 로그와 분리하여 파일이나 모니터링 시스템(Datadog 등)으로 보내는 것이 좋습니다.
audit_log = logging.getLogger("AuditLogger")
audit_log.setLevel(logging.INFO)

class SystemAuditLogger:
    """에이전트의 결정론적 판단과 사용자의 승인 내역을 기록하는 보안용 로거"""

    @staticmethod
    def record_transition(state: ElectricAgentState, phase: WorkflowPhase, details: str = ""):
        """상태 변경 이력을 기록합니다."""
        entry = AuditLogEntry(
            phase=phase.value,
            action="STATE_TRANSITION",
            details=details
        )
        state.audit_logs.append(entry)
        audit_log.info(f"[TRANSITION] {state.session_id} | {phase.value} | {details}")

    @staticmethod
    def record_violation(state: ElectricAgentState, target_handle: str, rule_id: str, reason: str):
        """Evaluator(Python)가 찾아낸 법규 위반 사항을 기록합니다."""
        details = f"Entity [{target_handle}] violated Rule [{rule_id}]: {reason}"
        entry = AuditLogEntry(
            phase=WorkflowPhase.EVALUATED.value,
            action="VIOLATION_DETECTED",
            details=details
        )
        state.audit_logs.append(entry)
        audit_log.warning(f"[VIOLATION] {state.session_id} | {details}")

    @staticmethod
    def record_modification_plan(state: ElectricAgentState, target_handle: str, plan_desc: str):
        """Planner(LLM)가 제안한 수정 전략을 기록합니다."""
        details = f"Plan for Entity [{target_handle}]: {plan_desc}"
        entry = AuditLogEntry(
            phase=WorkflowPhase.PLANNED.value,
            action="PLAN_CREATED",
            details=details
        )
        state.audit_logs.append(entry)
        audit_log.info(f"[PLAN] {state.session_id} | {details}")

    @staticmethod
    def record_user_approval(state: ElectricAgentState, user_id: str, action: str, comment: str = ""):
        """사용자(HITL)의 승인/반려 내역을 기록합니다. (가장 중요한 감사 로그)"""
        details = f"User [{user_id}] performed [{action}]. Comment: {comment}"
        entry = AuditLogEntry(
            phase=WorkflowPhase.PENDING_APPROVAL.value,
            action=f"USER_{action.upper()}",
            details=details
        )
        state.audit_logs.append(entry)
        audit_log.info(f"[USER_ACTION] {state.session_id} | {details}")
        
    @staticmethod
    def record_validation_failure(state: ElectricAgentState, target_handle: str, conflict_details: str):
        """Validator가 수정한 좌표에서 물리적 간섭을 감지했을 때 기록합니다."""
        details = f"Validation failed for [{target_handle}]: {conflict_details}"
        entry = AuditLogEntry(
            phase=WorkflowPhase.VALIDATED.value,
            action="VALIDATION_FAILED",
            details=details
        )
        state.audit_logs.append(entry)
        audit_log.error(f"[VALIDATION] {state.session_id} | {details}")