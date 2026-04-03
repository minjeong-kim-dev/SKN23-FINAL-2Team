"""
File : backend/models/regulation.py
Author : 송주엽
Create : 2026-04-03
Description : 규정 코드 + pgvector 임베딩 모델 (DB-02, DB-03)

담당 : 송주엽
"""

import uuid
from sqlalchemy import String, Text, Integer
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.dialects.postgresql import UUID
from pgvector.sqlalchemy import Vector
from backend.core.database import Base


class Regulation(Base):
    __tablename__ = "regulations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    domain: Mapped[str] = mapped_column(String(32))          # 전기 / 배관 / 건축 / 소방
    code: Mapped[str] = mapped_column(String(128))           # 규정 코드 (e.g. KEC-200)
    title: Mapped[str] = mapped_column(String(512))
    content: Mapped[str] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(String(256))  # 출처 문서
    chunk_index: Mapped[int] = mapped_column(Integer, default=0)
    embedding: Mapped[list] = mapped_column(Vector(1536))    # pgvector 컬럼 (TODO: 송주엽 차원 확인)
