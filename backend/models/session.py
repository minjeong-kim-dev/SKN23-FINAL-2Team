"""
File : backend/models/session.py
Author : 송주엽
Create : 2026-04-03
Description : 검토 세션 ORM 모델 (DB-01)

담당 : 송주엽
"""

import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, Text, Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.dialects.postgresql import UUID
from backend.core.database import Base
import enum


class AgentType(str, enum.Enum):
    ELEC = "전기"
    PIPE = "배관"
    ARCH = "건축"
    FIRE = "소방"
    QC = "범용QC"
    FREE = "자유질의"


class SessionStatus(str, enum.Enum):
    PENDING = "pending"
    REVIEWING = "reviewing"
    DONE = "done"
    ERROR = "error"


class ReviewSession(Base):
    __tablename__ = "review_sessions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_type: Mapped[AgentType] = mapped_column(SAEnum(AgentType), nullable=False)
    status: Mapped[SessionStatus] = mapped_column(SAEnum(SessionStatus), default=SessionStatus.PENDING)
    title: Mapped[str | None] = mapped_column(String(256), default="새 대화")
    dwg_filename: Mapped[str | None] = mapped_column(String(512))
    cad_json: Mapped[str | None] = mapped_column(Text)       # CAD 추출 JSON
    result_json: Mapped[str | None] = mapped_column(Text)    # AI 검토 결과 JSON
    api_key: Mapped[str | None] = mapped_column(String(64))  # 요청자 API 키
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
