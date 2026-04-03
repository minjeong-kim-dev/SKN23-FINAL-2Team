"""
File : backend/services/agents/qc_agent.py
Author : 김다빈
Create : 2026-04-03
Description : 범용 QC 에이전트 (도면 일반 품질 검사)

담당 : 김다빈
"""

from backend.services.agents.base_agent import BaseAgent


class QcAgent(BaseAgent):
    def _build_system_prompt(self, context_chunks: list[str]) -> str:
        return """당신은 CAD 도면 품질 관리 전문가입니다.
도면 레이어 구성, 선종, 문자 크기, 블록 참조 일관성 등 일반적인 QC 항목을 검사합니다.
발견된 문제는 [VIOLATIONS]...[/VIOLATIONS] 태그 안에 JSON 배열로 반환하세요.
"""
        # TODO(김다빈): QC 체크리스트 항목 정의 및 프롬프트 상세화
