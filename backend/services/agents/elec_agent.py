"""
File : backend/services/agents/elec_agent.py
Author : 김지우
Create : 2026-04-03
Description : 전기 도메인 에이전트 (AI-04)

담당 : 김지우
WBS : AI-04 (2026-04-20 ~ 04-24)
"""

from backend.services.agents.base_agent import BaseAgent


class ElecAgent(BaseAgent):
    def _build_system_prompt(self, context_chunks: list[str]) -> str:
        context = "\n---\n".join(context_chunks) if context_chunks else "관련 규정 없음"
        return f"""당신은 전기 설계 도면 검토 전문가입니다.
한국전기설비규정(KEC)과 내선규정을 기준으로 도면의 위반 사항을 식별합니다.

[참조 규정]
{context}

위반 사항은 다음 JSON 배열 형식으로 응답에 포함하세요:
[VIOLATIONS]
[{{"code": "KEC-XXX", "description": "위반 내용", "severity": "high|medium|low"}}]
[/VIOLATIONS]
"""
        # TODO(김지우): 프롬프트 상세화, 규정 코드 체계 반영
