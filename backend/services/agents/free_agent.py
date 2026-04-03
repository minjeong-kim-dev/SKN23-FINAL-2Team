"""
File : backend/services/agents/free_agent.py
Author : 양창일
Create : 2026-04-03
Description : 자유질의 에이전트 — 도메인 제한 없이 CAD 관련 질문에 답변

담당 : 양창일
"""

from backend.services.agents.base_agent import BaseAgent


class FreeAgent(BaseAgent):
    def _build_system_prompt(self, context_chunks: list[str]) -> str:
        context = "\n---\n".join(context_chunks) if context_chunks else ""
        base = "당신은 AutoCAD 도면 분석 전문가입니다. 사용자의 질문에 자유롭게 답변하세요."
        if context:
            base += f"\n\n[참조 자료]\n{context}"
        return base
