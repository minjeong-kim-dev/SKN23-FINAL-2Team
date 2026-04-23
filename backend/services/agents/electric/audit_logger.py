"""
File    : backend/services/agents/electric/audit_logger.py
Author  : 김지우
Description : 대화형 전기 에이전트의 행동 및 도구 사용 기록을 추적하는 시스템 로거
"""
import logging
from datetime import datetime
from backend.services.agents.electric.schemas import ElectricAgentState, AuditLogEntry

logger = logging.getLogger(__name__)

class SystemAuditLogger:
    def __init__(self):
        self.logger = logging.getLogger("ElectricAgent.Audit")

    def record_action(self, state: ElectricAgentState, phase: str, action: str, details: str) -> ElectricAgentState:
        """
        에이전트의 주요 행동(도구 사용, 상태 변경)을 State 내부에 기록하고,
        동시에 백엔드 로그 시스템에 출력합니다.
        """
        entry = AuditLogEntry(
            timestamp=datetime.now().isoformat(),
            phase=phase,
            action=action,
            details=details
        )
        
        # State의 audit_logs 배열에 누적 (나중에 S3/Redis로 자동 저장됨)
        state.audit_logs.append(entry)
        
        # 서버 콘솔 및 파일 로그
        self.logger.info(f"[AUDIT] Session: {state.session_id} | Phase: {phase} | Action: {action} | Details: {details}")
        
        return state

    def record_tool_call(self, state: ElectricAgentState, tool_name: str, arguments: dict):
        """LLM이 특정 도구를 호출했을 때의 전용 로깅 메서드"""
        details = f"Tool '{tool_name}' invoked with args: {arguments}"
        return self.record_action(state, state.current_phase.value, "TOOL_CALL", details)

    def record_violation(
        self,
        state: ElectricAgentState,
        object_id: str | None,
        violation_type: str | None,
        reason: str | None,
    ) -> ElectricAgentState:
        details = f"object_id={object_id} type={violation_type} reason={reason}"
        return self.record_action(state, state.current_phase.value, "VIOLATION", details)