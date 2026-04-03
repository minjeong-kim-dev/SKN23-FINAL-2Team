"""
File    : backend/models/user.py
Author  : 김민정
WBS     : INF-02, PAY-01, PAY-02
Create  : 2026-04-03
Description :
    회원, API 키, 결제, 사용량 로그 ORM 모델.
    PostgreSQL 단일 컨테이너에 일반 DB + pgvector 통합 구성.

    테이블 구성:
        users       - 회원 정보 (이메일, 소셜 로그인, 비밀번호 해시)
        api_keys    - 발급된 API 키 (sk-xxxx 형식, 플랜 연결)
        payments    - 결제 이력 (PG사 트랜잭션 ID, 플랜, 금액)
        usage_logs  - API 호출 기록 (키별 카운트, 타임스탬프)

TODO(김민정):
    - WEB-02: 회원가입 시 이메일 인증 토큰 컬럼 추가
    - PAY-01: 결제 완료 후 api_keys 자동 생성 로직 연동
    - PAY-02: UUID v4 기반 키 생성 (sk-xxxx-xxxx-xxxx 36자 형식)
    - PAY-03: 플랜별 usage 한도 컬럼 추가
"""

import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, Boolean, Integer, Numeric, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.dialects.postgresql import UUID
from backend.core.database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(256), unique=True, nullable=False)
    hashed_password: Mapped[str | None] = mapped_column(String(256))      # 소셜 로그인 시 None
    oauth_provider: Mapped[str | None] = mapped_column(String(32))        # "google" | None
    oauth_sub: Mapped[str | None] = mapped_column(String(256))            # Google sub ID
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)     # 이메일 인증 여부
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    api_keys: Mapped[list["ApiKey"]] = relationship(back_populates="user")
    payments: Mapped[list["Payment"]] = relationship(back_populates="user")


class ApiKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)   # sk-xxxx-xxxx-xxxx
    plan: Mapped[str] = mapped_column(String(32), default="Professional")       # Professional | Enterprise
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="api_keys")
    usage_logs: Mapped[list["UsageLog"]] = relationship(back_populates="api_key")


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    pg_transaction_id: Mapped[str] = mapped_column(String(128))   # 포트원/토스페이먼츠 트랜잭션 ID
    plan: Mapped[str] = mapped_column(String(32))
    amount: Mapped[float] = mapped_column(Numeric(10, 2))
    currency: Mapped[str] = mapped_column(String(8), default="KRW")
    status: Mapped[str] = mapped_column(String(32), default="completed")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="payments")


class UsageLog(Base):
    __tablename__ = "usage_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    api_key_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("api_keys.id"), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(128))    # 호출된 API 경로
    method: Mapped[str] = mapped_column(String(8))        # GET | POST
    status_code: Mapped[int] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    api_key: Mapped["ApiKey"] = relationship(back_populates="usage_logs")
