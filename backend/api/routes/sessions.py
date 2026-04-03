"""
File : backend/api/routes/sessions.py
Author : 송주엽
Create : 2026-04-03
Description : 세션 생성/조회 API (API-03)

담당 : 송주엽
"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from backend.core.database import get_session
from backend.api.schemas.session import SessionCreate, SessionResponse
from backend.models.session import ReviewSession, AgentType
import uuid

router = APIRouter()


@router.post("/sessions", response_model=SessionResponse)
async def create_session(body: SessionCreate, db: AsyncSession = Depends(get_session)):
    """
    새 검토 세션 생성.
    C#에서 에이전트 명령(AELEC 등) 실행 시 먼저 세션을 만든 뒤 session_id를 캐드에 돌려준다.
    TODO(송주엽): api_key 헤더 인증 추가
    """
    session = ReviewSession(
        id=uuid.uuid4(),
        agent_type=AgentType(body.agent_type),
        dwg_filename=body.dwg_filename,
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


@router.get("/sessions/{session_id}", response_model=SessionResponse)
async def get_session_detail(session_id: uuid.UUID, db: AsyncSession = Depends(get_session)):
    """세션 상태 조회 — C#이 폴링으로 진행률 확인"""
    from sqlalchemy import select
    result = await db.execute(select(ReviewSession).where(ReviewSession.id == session_id))
    session = result.scalar_one_or_none()
    if not session:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Session not found")
    return session
