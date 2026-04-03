"""
File : backend/services/agents/pipe_agent.py
Author : 송주엽
Create : 2026-04-03
Description : 배관 도메인 에이전트 (AI-05)

담당 : 송주엽
WBS : AI-05 (2026-04-20 ~ 04-24)
"""

from backend.services.agents.base_agent import BaseAgent


class PipeAgent(BaseAgent):
    def _build_system_prompt(self, context_chunks: list[str]) -> str:
        context = "\n---\n".join(context_chunks) if context_chunks else "관련 규정 없음"
        return f"""당신은 배관 설계 도면 검토 전문가입니다.
KS B 규격 및 배관설비 기준을 바탕으로 도면의 위반 사항을 식별합니다.

[참조 규정]
{context}

위반 사항은 [VIOLATIONS]...[/VIOLATIONS] 태그 안에 JSON 배열로 반환하세요.
"""
        # TODO(송주엽): 배관 규정 코드 체계 및 프롬프트 상세화
