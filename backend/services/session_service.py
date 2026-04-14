"""
File    : backend/services/session_service.py
Author  : 양창일
Create  : 2026-04-13
Description : chat_sessions 생성 및 조회를 처리하는 서비스

Modification History :
    - 2026-04-13 (양창일) : 세션 생성 및 조회 함수 추가
    - 2026-04-14 (양창일) : devices 존재 여부를 선검증하도록 수정
"""

import json

from sqlalchemy import text
from sqlalchemy.orm import Session


def create_chat_session(
    db: Session,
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
    device_row = db.execute(device_query, {"device_id": device_id}).first()
    if device_row is None:
        raise ValueError("Device not found. Create or use an existing devices.id first.")

    query = text(
        """
        INSERT INTO chat_sessions (device_id, domain_type, session_title, context_state)
        VALUES (
            :device_id,
            :domain_type,
            :session_title,
            CAST(:context_state AS JSONB)
        )
        RETURNING id, device_id, domain_type, session_title, context_state
        """
    )
    result = db.execute(
        query,
        {
            "device_id": device_id,
            "domain_type": domain_type,
            "session_title": session_title,
            "context_state": json.dumps({}, ensure_ascii=False),
        },
    )
    db.commit()
    row = result.mappings().one()
    return {
        "session_id": str(row["id"]),
        "device_id": str(row["device_id"]),
        "domain_type": str(row["domain_type"]),
        "session_title": str(row["session_title"]),
        "context_state": row["context_state"] or {},
    }


def get_chat_session(db: Session, session_id: str) -> dict:
    query = text(
        """
        SELECT id, device_id, domain_type, session_title, context_state
        FROM chat_sessions
        WHERE id = :session_id
        """
    )
    row = db.execute(query, {"session_id": session_id}).mappings().first()
    if row is None:
        raise ValueError("Session not found")

    return {
        "session_id": str(row["id"]),
        "device_id": str(row["device_id"]),
        "domain_type": str(row["domain_type"]),
        "session_title": str(row["session_title"]),
        "context_state": row["context_state"] or {},
    }
