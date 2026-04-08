"""
File    : backend/services/agent_service.py
Author  : 양창일
Create  : 2026-04-07
Description : 각 agent 분류하여 호출하는 서비스

Modification History :
    - 2026-04-07 (양창일) : 초기 구조 생성
    - 2026-04-08 (양창일) : 고정 도메인 검증 및 공통 응답 데이터 정리
"""

from typing import Any

from backend.api.schemas.agent import AGENT_DOMAINS, AgentDomain


class AgentService:
    def __init__(self):
        self.supported_domains = set(AGENT_DOMAINS)

    async def run(self, domain: AgentDomain, payload: dict[str, Any]) -> dict[str, Any]:
        if domain not in self.supported_domains:
            raise ValueError("Invalid domain")

        return {
            "domain": domain,
            "received_payload": payload,
        }
