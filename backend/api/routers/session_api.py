"""
File    : backend/api/routers/session_api.py
Author  : 양창일
Create  : 2026-04-13
Description : chat session 생성 및 조회 API 라우터

Modification History :
    - 2026-04-13 (양창일) : 초기 구조 생성
    - 2026-04-14 (양창일) : device 미존재 시 400 응답으로 처리하도록 수정
    - 2026-04-19 (김지우) : 비동기 연결(AsyncSession) 대응에 따른 await 추가
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from backend.api.schemas.session import SessionCreateRequest, SessionResponse
from backend.core.database import get_db
from backend.services.session_service import create_chat_session, get_chat_session

router = APIRouter()


@router.post("/sessions", response_model=SessionResponse)
async def create_session(body: SessionCreateRequest, db: AsyncSession = Depends(get_db)):
    try:
        return await create_chat_session(
            db=db,
            device_id=str(body.device_id),
            domain_type=body.domain_type,
            session_title=body.session_title,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sessions/{session_id}", response_model=SessionResponse)
async def get_session(session_id: str, db: AsyncSession = Depends(get_db)):
    try:
        return await get_chat_session(db, session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/sessions/{session_id}", status_code=204)
async def delete_session(session_id: str, db: AsyncSession = Depends(get_db)):
    """세션과 관련 데이터(메시지, 검토 결과)를 모두 삭제합니다."""
    # FK CASCADE가 없을 경우를 대비해 순서대로 삭제
    await db.execute(text("DELETE FROM chat_messages   WHERE session_id = :sid"), {"sid": session_id})
    await db.execute(text("DELETE FROM review_results  WHERE session_id = :sid"), {"sid": session_id})
    result = await db.execute(text("DELETE FROM chat_sessions WHERE id = :sid"), {"sid": session_id})
    await db.commit()
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="세션을 찾을 수 없습니다.")
