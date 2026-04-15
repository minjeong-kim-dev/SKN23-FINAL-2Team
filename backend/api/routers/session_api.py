"""
File    : backend/api/routers/session_api.py
Author  : 양창일
Create  : 2026-04-13
Description : chat session 생성 및 조회 API 라우터

Modification History :
    - 2026-04-13 (양창일) : 초기 구조 생성
    - 2026-04-14 (양창일) : device 미존재 시 400 응답으로 처리하도록 수정
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.schemas.session import SessionCreateRequest, SessionResponse
from backend.core.database import get_db
from backend.services.session_service import create_chat_session, get_chat_session

router = APIRouter()


@router.post("/sessions", response_model=SessionResponse)
async def create_session(body: SessionCreateRequest, db: Session = Depends(get_db)):
    try:
        return create_chat_session(
            db=db,
            device_id=str(body.device_id),
            domain_type=body.domain_type,
            session_title=body.session_title,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sessions/{session_id}", response_model=SessionResponse)
async def get_session(session_id: str, db: Session = Depends(get_db)):
    try:
        return get_chat_session(db, session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
