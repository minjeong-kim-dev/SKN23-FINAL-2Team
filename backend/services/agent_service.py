"""
File    : backend/services/agent_service.py
Author  : 양창일
Create  : 2026-04-07
Description : 각 agent 분류하여 호출하는 서비스

Modification History :
    - 2026-04-07 (양창일) : 초기 구조 생성
    - 2026-04-08 (양창일) : 고정 도메인 검증 및 공통 응답 데이터 정리
    - 2026-04-08 (양창일) : 도메인별 agent 인스턴스 연결 구조로 변경
"""

from typing import Any

from backend.api.schemas.agent import AgentDomain
from backend.services.agents.architecture.architecture_agent import ArchitectureAgent
from backend.services.agents.electric.electric_agent import ElectricAgent
from backend.services.agents.fire.fire_agent import FireAgent
from backend.services.agents.piping.piping_agent import PipingAgent


class AgentService:
    def __init__(self):
        self.agents = {
            "arch": ArchitectureAgent(),
            "elec": ElectricAgent(),
            "fire": FireAgent(),
            "pipe": PipingAgent(),
        }

    async def run(self, domain: AgentDomain, payload: dict[str, Any], db=None) -> dict[str, Any]:
        agent = self.agents.get(domain)
        if agent is None:
            raise ValueError("Invalid domain")

        return await agent.run(payload, db=db)
