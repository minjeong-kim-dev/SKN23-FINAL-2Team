"""
File : backend/services/agent_service.py
Author : 양창일
Create : 2026-04-03
Description : 에이전트 라우팅 서비스 (AI-01)
              agent_type에 따라 각 도메인 에이전트를 호출한다.

담당 : 양창일 (라우팅), 각 에이전트 담당자 (도메인 로직)
"""

from sqlalchemy.ext.asyncio import AsyncSession
from backend.api.schemas.chat import ChatRequest, ChatResponse
from backend.services.agents.base_agent import BaseAgent


class AgentService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def handle(self, req: ChatRequest) -> ChatResponse:
        agent = self._get_agent(req.agent_type)
        return await agent.run(req)

    def _get_agent(self, agent_type: str) -> BaseAgent:
        # 지연 import — 각 담당자가 파일을 채우면 자동 반영
        match agent_type:
            case "전기":
                from backend.services.agents.elec_agent import ElecAgent
                return ElecAgent(self.db)
            case "배관":
                from backend.services.agents.pipe_agent import PipeAgent
                return PipeAgent(self.db)
            case "건축":
                from backend.services.agents.arch_agent import ArchAgent
                return ArchAgent(self.db)
            case "소방":
                from backend.services.agents.fire_agent import FireAgent
                return FireAgent(self.db)
            case "범용QC":
                from backend.services.agents.qc_agent import QcAgent
                return QcAgent(self.db)
            case _:
                from backend.services.agents.free_agent import FreeAgent
                return FreeAgent(self.db)
