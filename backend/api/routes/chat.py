"""
File : backend/api/routes/chat.py
Author : 양창일
Create : 2026-04-03
Description : 대화 세션 API — 에이전트에게 메시지를 전달하고 응답을 반환 (API-01)

담당 : 양창일 (라우터), 각 에이전트 담당자가 services/agents/ 파일 구현
"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from backend.core.database import get_session
from backend.api.schemas.chat import ChatRequest, ChatResponse
from backend.services.agent_service import AgentService

router = APIRouter()


@router.post("/chat", response_model=ChatResponse)
async def chat(body: ChatRequest, db: AsyncSession = Depends(get_session)):
    """
    React UI → 백엔드 → 에이전트 → LLM 파이프라인.

    에이전트 라우팅:
      전기  → services/agents/elec_agent.py  (담당: 김지우)
      배관  → services/agents/pipe_agent.py  (담당: 송주엽)
      건축  → services/agents/arch_agent.py  (담당: 김다빈)
      소방  → services/agents/fire_agent.py  (담당: 김민정)
      범용QC → services/agents/qc_agent.py   (담당: 김다빈)
      자유질의 → services/agents/free_agent.py (담당: 양창일)
    """
    service = AgentService(db)
    return await service.handle(body)
