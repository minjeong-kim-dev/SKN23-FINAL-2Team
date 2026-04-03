"""
File : backend/services/agents/arch_agent.py
Author : 김다빈
Create : 2026-04-03
Description : 건축 도메인 에이전트 (AI-06)

담당 : 김다빈
WBS : AI-06 (2026-04-16 ~ 04-21)
"""

from backend.services.agents.base_agent import BaseAgent


class ArchAgent(BaseAgent):
    def _build_system_prompt(self, context_chunks: list[str]) -> str:
        context = "\n---\n".join(context_chunks) if context_chunks else "관련 규정 없음"
        return f"""당신은 건축 설계 도면 검토 전문가입니다.
건축법, 건축물 피난·방화 구조 기준을 바탕으로 도면의 위반 사항을 식별합니다.

[참조 규정]
{context}

위반 사항은 [VIOLATIONS]...[/VIOLATIONS] 태그 안에 JSON 배열로 반환하세요.
"""
        # TODO(김다빈): 건축 규정 코드 체계 및 프롬프트 상세화
