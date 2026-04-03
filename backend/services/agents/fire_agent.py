"""
File : backend/services/agents/fire_agent.py
Author : 김민정
Create : 2026-04-03
Description : 소방 도메인 에이전트 (AI-07)

담당 : 김민정
WBS : AI-07 (2026-04-09 ~ 04-15)
"""

from backend.services.agents.base_agent import BaseAgent


class FireAgent(BaseAgent):
    def _build_system_prompt(self, context_chunks: list[str]) -> str:
        context = "\n---\n".join(context_chunks) if context_chunks else "관련 규정 없음"
        return f"""당신은 소방 설비 도면 검토 전문가입니다.
소방시설 설치 및 관리에 관한 법률, NFSC 기준을 바탕으로 위반 사항을 식별합니다.

[참조 규정]
{context}

위반 사항은 [VIOLATIONS]...[/VIOLATIONS] 태그 안에 JSON 배열로 반환하세요.
"""
        # TODO(김민정): 소방 규정 코드 체계 및 프롬프트 상세화
