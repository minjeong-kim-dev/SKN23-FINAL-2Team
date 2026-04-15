"""
File    : backend/services/memory_service.py
Author  : 양창일
Create  : 2026-04-15
Description : chat_sessions 의 summary_text 와 recent_chat 을 독립적으로 관리하는 서비스

Modification History :
    - 2026-04-15 (양창일) : TEXT 기반 메모리 저장 함수 추가
"""

from sqlalchemy import text
from sqlalchemy.orm import Session


def load_session_memory(db: Session, session_id: str) -> dict[str, str]:
    query = text(
        """
        SELECT summary_text, recent_chat
        FROM chat_sessions
        WHERE id = :session_id
        """
    )
    row = db.execute(query, {"session_id": session_id}).mappings().first()
    if row is None:
        raise ValueError("Session not found")

    return {
        "summary_text": str(row["summary_text"] or ""),
        "recent_chat": str(row["recent_chat"] or ""),
    }


def update_summary_text(db: Session, session_id: str, summary_text: str) -> None:
    query = text(
        """
        UPDATE chat_sessions
        SET summary_text = :summary_text,
            updated_at = NOW()
        WHERE id = :session_id
        """
    )
    db.execute(query, {"session_id": session_id, "summary_text": summary_text})
    db.commit()


def update_recent_chat(db: Session, session_id: str, recent_chat: str) -> None:
    query = text(
        """
        UPDATE chat_sessions
        SET recent_chat = :recent_chat,
            updated_at = NOW()
        WHERE id = :session_id
        """
    )
    db.execute(query, {"session_id": session_id, "recent_chat": recent_chat})
    db.commit()
