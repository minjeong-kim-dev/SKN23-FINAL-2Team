"""
File : backend/core/database.py
Author : 송주엽
Create : 2026-04-03
Description : SQLAlchemy async 엔진 + pgvector 세션 팩토리

담당 : 송주엽 (DB-01 ~ DB-06)
"""

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import DeclarativeBase
from backend.core.config import settings

engine = create_async_engine(settings.DATABASE_URL, echo=False, pool_pre_ping=True)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def init_db():
    """앱 시작 시 테이블 생성 (개발용; 운영은 Alembic 마이그레이션 사용)"""
    async with engine.begin() as conn:
        # pgvector 확장 활성화
        await conn.execute(__import__("sqlalchemy").text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)


async def get_session() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session
