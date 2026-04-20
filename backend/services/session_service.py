"""
File    : backend/services/session_service.py
Author  : 양창일
Create  : 2026-04-13
Description : chat_sessions 생성 및 조회를 처리하는 서비스

Modification History :
    - 2026-04-13 (양창일) : 세션 생성 및 조회 함수 추가
    - 2026-04-14 (양창일) : devices 존재 여부를 선검증하도록 수정
    - 2026-04-15 (양창일) : summary_text recent_chat 컬럼 기반 응답으로 변경
    - 2026-04-19 (김지우) : AsyncSession 대응을 위한 함수 비동기화 적용
"""

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text


async def create_chat_session(
    db: AsyncSession,
    device_id: str,
    domain_type: str,
    session_title: str,
) -> dict:
    device_query = text(
        """
        SELECT id
        FROM devices
        WHERE id = :device_id
        """
    )
    result = await db.execute(device_query, {"device_id": device_id})
    device_row = result.first()
    if device_row is None:
        raise ValueError("Device not found. Create or use an existing devices.id first.")

    query = text(
        """
        INSERT INTO chat_sessions (device_id, domain_type, session_title, summary_text, recent_chat)
        VALUES (
            :device_id,
            :domain_type,
            :session_title,
            :summary_text,
            :recent_chat
        )
        RETURNING id, device_id, domain_type, session_title, summary_text, recent_chat
        """
    )
    result = await db.execute(
        query,
        {
            "device_id": device_id,
            "domain_type": domain_type,
            "session_title": session_title,
            "summary_text": "",
            "recent_chat": "",
        },
    )
    await db.commit()
    row = result.mappings().one()
    return {
        "session_id": str(row["id"]),
        "device_id": str(row["device_id"]),
        "domain_type": str(row["domain_type"]),
        "session_title": str(row["session_title"]),
        "summary_text": str(row["summary_text"] or ""),
        "recent_chat": str(row["recent_chat"] or ""),
    }


async def get_chat_session(db: AsyncSession, session_id: str) -> dict:
    query = text(
        """
        SELECT id, device_id, domain_type, session_title, summary_text, recent_chat
        FROM chat_sessions
        WHERE id = :session_id
        """
    )
    result = await db.execute(query, {"session_id": session_id})
    row = result.mappings().first()
    if row is None:
        raise ValueError("Session not found")

    return {
        "session_id": str(row["id"]),
        "device_id": str(row["device_id"]),
        "domain_type": str(row["domain_type"]),
        "session_title": str(row["session_title"]),
        "summary_text": str(row["summary_text"] or ""),
        "recent_chat": str(row["recent_chat"] or ""),
    }
