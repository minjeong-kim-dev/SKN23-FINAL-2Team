"""
File : backend/api/routes/sessions.py
Author : 송주엽 / 수정: 김다빈
Create : 2026-04-03
Modified : 2026-04-06
Description : 세션 CRUD API (API-03)
    - POST   /sessions                → 새 세션 생성
    - GET    /sessions                → 에이전트별 세션 목록 조회
    - GET    /sessions/{id}           → 세션 상세 조회
    - DELETE /sessions/{id}           → 세션 삭제
    - GET    /sessions/{id}/messages  → 세션 메시지 목록
    - POST   /sessions/{id}/messages  → 세션에 메시지 추가

담당 : 송주엽 (라우팅), 김다빈 (메시지/목록 API 추가)
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from backend.core.database import get_session
from backend.api.schemas.session import SessionCreate, SessionResponse
from backend.models.session import ReviewSession, AgentType
from backend.models.chat_message import ChatMessage
from pydantic import BaseModel
from datetime import datetime
import uuid

router = APIRouter()


# ── 스키마 ─────────────────────────────────────────────────────────

class SessionListItem(BaseModel):
    id: uuid.UUID
    agent_type: str
    title: str | None
    dwg_filename: str | None
    created_at: datetime
    message_count: int = 0

    model_config = {"from_attributes": True}


class MessageCreate(BaseModel):
    role: str        # "user" | "agent"
    content: str


class MessageResponse(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    role: str
    content: str
    created_at: datetime

    model_config = {"from_attributes": True}


# ── 세션 생성 ───────────────────────────────────────────────────────

@router.post("/sessions", response_model=SessionResponse)
async def create_session(body: SessionCreate, db: AsyncSession = Depends(get_session)):
    """새 검토 세션 생성."""
    session = ReviewSession(
        id=uuid.uuid4(),
        agent_type=AgentType(body.agent_type),
        dwg_filename=body.dwg_filename,
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


# ── 에이전트별 세션 목록 조회 ────────────────────────────────────────

@router.get("/sessions", response_model=list[SessionListItem])
async def list_sessions(
    agent_type: str = Query(..., description="에이전트 유형 (전기/배관/건축/소방/범용QC/자유질의)"),
    db: AsyncSession = Depends(get_session)
):
    """에이전트별 세션 목록 조회 — React 대화기록 리스트에 사용."""
    stmt = (
        select(ReviewSession)
        .where(ReviewSession.agent_type == AgentType(agent_type))
        .order_by(ReviewSession.created_at.desc())
    )
    result = await db.execute(stmt)
    sessions = result.scalars().all()

    items = []
    for s in sessions:
        # 메시지 수 카운트
        msg_stmt = select(ChatMessage).where(ChatMessage.session_id == s.id)
        msg_result = await db.execute(msg_stmt)
        msg_count = len(msg_result.scalars().all())

        items.append(SessionListItem(
            id=s.id,
            agent_type=s.agent_type.value,
            title=s.title,
            dwg_filename=s.dwg_filename,
            created_at=s.created_at,
            message_count=msg_count,
        ))

    return items


# ── 세션 상세 조회 ──────────────────────────────────────────────────

@router.get("/sessions/{session_id}", response_model=SessionResponse)
async def get_session_detail(session_id: uuid.UUID, db: AsyncSession = Depends(get_session)):
    """세션 상태 조회"""
    result = await db.execute(select(ReviewSession).where(ReviewSession.id == session_id))
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


# ── 세션 삭제 ───────────────────────────────────────────────────────

@router.delete("/sessions/{session_id}", status_code=204)
async def delete_session_endpoint(session_id: uuid.UUID, db: AsyncSession = Depends(get_session)):
    """세션 및 관련 메시지 삭제."""
    # 메시지 먼저 삭제
    await db.execute(delete(ChatMessage).where(ChatMessage.session_id == session_id))
    # 세션 삭제
    result = await db.execute(select(ReviewSession).where(ReviewSession.id == session_id))
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    await db.delete(session)
    await db.commit()


# ── 세션 메시지 목록 조회 ────────────────────────────────────────────

@router.get("/sessions/{session_id}/messages", response_model=list[MessageResponse])
async def list_messages(session_id: uuid.UUID, db: AsyncSession = Depends(get_session)):
    """세션 내 메시지 목록을 시간순으로 반환."""
    stmt = (
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at.asc())
    )
    result = await db.execute(stmt)
    return result.scalars().all()


# ── 세션에 메시지 추가 ──────────────────────────────────────────────

@router.post("/sessions/{session_id}/messages", response_model=MessageResponse)
async def add_message(
    session_id: uuid.UUID,
    body: MessageCreate,
    db: AsyncSession = Depends(get_session)
):
    """세션에 새 메시지를 추가한다."""
    # 세션 존재 확인
    result = await db.execute(select(ReviewSession).where(ReviewSession.id == session_id))
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    msg = ChatMessage(
        id=uuid.uuid4(),
        session_id=session_id,
        role=body.role,
        content=body.content,
    )
    db.add(msg)

    # 첫 user 메시지이면 세션 제목 업데이트
    if body.role == "user" and session.title == "새 대화":
        session.title = body.content[:30] + ("..." if len(body.content) > 30 else "")

    await db.commit()
    await db.refresh(msg)
    return msg
