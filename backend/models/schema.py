"""
File    : backend/models/schema.py
Author  : 김지우
Create  : 2026-04-13
Description : Cadence AI Agent 전체 시스템 데이터베이스 모델 (SQLAlchemy ORM)

Modification History :
    - 2026-04-14 (김지우) : DB 스키마 업데이트
    - 2026-04-15 (양창일) : chat_sessions 기억 저장 구조를 TEXT 기반으로 리팩토링
    - 2026-04-15 (송주엽) : chat_messages/review_results JSONB → TEXT, review_results action 컬럼 추가
    - 2026-04-16 (송주엽) : Seat Add-on 과금 모델 반영
                            payments — payment_type / added_seats / proration_days 추가
                            organizations — daily_token_limit 추가
                            subscription_plans 마스터 테이블 추가
                            payments.payment_type — 'plan_upgrade' 값 추가
                            api_usage_logs — (org_id, date_dt) 복합 인덱스 추가
"""

from sqlalchemy import Boolean, Column, DateTime, Numeric, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func
from sqlalchemy.types import UserDefinedType

from pgvector.sqlalchemy import Vector

from backend.core.database import Base


class BoxType(UserDefinedType):
    def get_col_spec(self, **kw):
        return "BOX"


class SubscriptionPlan(Base):
    """
    요금제 마스터 테이블.
    plan 코드별 가격·시트·주기 정보를 저장합니다.
    업그레이드 차액(Proration) 계산 시 이 테이블을 조회합니다.
    """
    __tablename__ = "subscription_plans"
    plan_code               = Column(String(20), primary_key=True)   # 'basic', 'pro_yearly' 등
    plan_name               = Column(String(50), nullable=False)      # UI 표시명 (예: "프로 연간 구독")
    billing_cycle           = Column(String(20), nullable=False, default="yearly")  # 'monthly' | 'yearly'
    base_price              = Column(Numeric(12, 2), nullable=False)  # 기본 구독 요금
    base_seats              = Column(Integer, nullable=False)         # 기본 제공 시트 수
    addon_price_per_seat    = Column(Numeric(12, 2), nullable=False)  # 추가 시트 1개당 단가
    daily_request_limit     = Column(Integer, nullable=False, default=10000)  # 플랜 기본 일일 API 한도
    daily_token_limit       = Column(Integer, nullable=True)          # 플랜 기본 일일 토큰 한도 (NULL=무제한)
    per_seat_request_bonus  = Column(Integer, nullable=False, default=500)   # 시트 1개 추가 시 일일 요청 추가분
    is_active               = Column(Boolean, nullable=False, default=True)   # 현재 판매 중 여부


class SystemAdmin(Base):
    __tablename__ = "system_admins"
    id = Column(String, primary_key=True, index=True)
    email = Column(String, unique=True, index=True)
    password_hash = Column(String)
    role = Column(String, default="super_admin")
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Organization(Base):
    __tablename__ = "organizations"
    id = Column(String, primary_key=True, index=True)
    company_name = Column(String)
    admin_email = Column(String, unique=True)
    password_hash = Column(String)
    plan = Column(String, default="basic")
    max_seats = Column(Integer)
    daily_request_limit = Column(Integer, default=10000)
    daily_token_limit = Column(Integer, nullable=True)          # 일일 토큰 소모 상한 (AI 비용 안전장치)
    business_reg_number = Column(String)
    business_reg_s3_url = Column(String)
    verification_status = Column(String, default="pending")
    verified_by = Column(String, nullable=True)
    verified_at = Column(DateTime(timezone=True), nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class License(Base):
    __tablename__ = "licenses"
    id = Column(String, primary_key=True, index=True)
    org_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"))
    api_key = Column(String, unique=True, index=True)
    status = Column(String, default="active")
    starts_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Device(Base):
    __tablename__ = "devices"
    id = Column(String, primary_key=True, index=True)
    license_id = Column(String, ForeignKey("licenses.id", ondelete="CASCADE"))
    machine_id = Column(String, unique=True)
    hostname = Column(String, nullable=True)
    os_user = Column(String, nullable=True)
    display_name = Column(String, nullable=True)
    is_active = Column(Boolean, default=True)
    first_seen = Column(DateTime(timezone=True), server_default=func.now())
    last_seen = Column(DateTime(timezone=True), onupdate=func.now())


class Payment(Base):
    __tablename__ = "payments"
    id = Column(String, primary_key=True, index=True)
    org_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"))
    plan_name = Column(String)
    payment_type = Column(String(20), nullable=False, default="subscription")  # 'subscription' | 'seat_addon' | 'plan_upgrade'
    seats = Column(Integer, nullable=True)          # 해당 결제 시점 기준 기업 총 시트 수
    added_seats = Column(Integer, nullable=True)    # 이번 결제로 순수하게 추가 구매한 시트 수 (seat_addon 전용)
    proration_days = Column(Integer, nullable=True) # 일할 계산 적용 일수 (seat_addon 전용)
    amount = Column(Integer)
    payment_method = Column(String, nullable=True)
    pg_provider = Column(String, nullable=True)
    pg_transaction_id = Column(String, nullable=True)
    status = Column(String, default="pending")
    generated_license_id = Column(String, nullable=True)
    billing_period_start = Column(DateTime(timezone=True), nullable=True)
    billing_period_end = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)


class ApiUsageLog(Base):
    __tablename__ = "api_usage_logs"
    id = Column(String, primary_key=True, index=True)
    org_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"))
    license_id = Column(String, ForeignKey("licenses.id", ondelete="CASCADE"))
    date_dt = Column(DateTime(timezone=True))
    total_requests = Column(Integer, default=0)
    total_tokens_used = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    __table_args__ = (
        # 실시간 조직 단위 사용량 조회용 (SELECT SUM WHERE org_id=X AND date_dt=TODAY)
        Index("idx_api_usage_logs_org_date", "org_id", "date_dt"),
        # 라이선스 단위 일별 단건 보장 (UPSERT 기준키)
        Index("idx_api_usage_logs_license_date", "license_id", "date_dt", unique=True),
    )


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    id = Column(String, primary_key=True, index=True)
    device_id = Column(String, ForeignKey("devices.id", ondelete="CASCADE"))
    domain_type = Column(String)
    session_title = Column(String, nullable=True)
    summary_text = Column(Text, nullable=True, default="")
    recent_chat = Column(Text, nullable=True, default="")
    langgraph_thread_id = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=True)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id = Column(String, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("chat_sessions.id", ondelete="CASCADE"))
    role = Column(String)
    content = Column(Text)
    agent_name = Column(String, nullable=True)
    tool_calls = Column(Text, nullable=True)           # JSON 직렬화 문자열
    tool_call_id = Column(String, nullable=True)
    approval_status = Column(String, nullable=True)
    active_object_ids = Column(Text, nullable=True)    # JSON 직렬화 문자열
    token_count = Column(Integer, default=0)
    metadata_ = Column("metadata", Text, nullable=True) # JSON 직렬화 문자열
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class DocumentS3(Base):
    __tablename__ = "documents_s3"
    id = Column(String, primary_key=True, index=True)
    file_name = Column(String)
    s3_url = Column(Text)
    file_type = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(String, ForeignKey("documents_s3.id", ondelete="CASCADE"))
    chunk_index = Column(Integer, nullable=True)
    content = Column(Text)
    sparse_embedding = Column(JSONB, nullable=True)
    dense_embedding = Column(Vector(1024))
    domain = Column(String, nullable=True)
    category = Column(String, nullable=True)
    doc_name = Column(String, nullable=True)
    effective_date = Column(DateTime, nullable=True)
    section_id = Column(String, nullable=True)
    chunk_type = Column(String, nullable=True)
    __table_args__ = (
        Index("ix_perm_chunks_sparse_gin", sparse_embedding, postgresql_using="gin"),
        Index(
            "ix_perm_chunks_embedding_hnsw",
            dense_embedding,
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"dense_embedding": "vector_cosine_ops"},
        ),
    )


class TempDocument(Base):
    __tablename__ = "temp_documents"
    id = Column(String, primary_key=True, index=True)
    org_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"))
    device_id = Column(String, ForeignKey("devices.id", ondelete="SET NULL"), nullable=True)
    file_name = Column(String)
    temp_s3_url = Column(String)
    comment = Column(Text, nullable=True)
    status = Column(String, default="pending")
    expires_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class TempDocumentChunk(Base):
    __tablename__ = "temp_document_chunks"
    id = Column(Integer, primary_key=True, autoincrement=True)
    temp_document_id = Column(String, ForeignKey("temp_documents.id", ondelete="CASCADE"))
    org_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    chunk_index = Column(Integer, nullable=True)
    content = Column(Text)
    sparse_embedding = Column(JSONB, nullable=True)
    dense_embedding = Column(Vector(1024))
    domain = Column(String, nullable=True)
    category = Column(String, nullable=True)
    doc_name = Column(String, nullable=True)
    effective_date = Column(DateTime, nullable=True)
    section_id = Column(String, nullable=True)
    chunk_type = Column(String, nullable=True)
    __table_args__ = (
        Index("ix_temp_chunks_sparse_gin", sparse_embedding, postgresql_using="gin"),
        Index(
            "ix_temp_chunks_embedding_hnsw",
            dense_embedding,
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"dense_embedding": "vector_cosine_ops"},
        ),
    )


class StandardTerm(Base):
    __tablename__ = "standard_terms"
    id = Column(String, primary_key=True, index=True)
    domain_type = Column(String)
    category = Column(String, nullable=True)
    standard_name = Column(String)
    aliases = Column(JSONB, nullable=True)
    unit_type = Column(String, nullable=True)
    legal_reference = Column(String, nullable=True)
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MappingRule(Base):
    __tablename__ = "mapping_rules"
    id = Column(String, primary_key=True, index=True)
    org_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"))
    domain_type = Column(String)
    rule_type = Column(String, nullable=True)
    source_key = Column(String)
    style_config = Column(JSONB, nullable=True)
    standard_term_id = Column(String, ForeignKey("standard_terms.id", ondelete="RESTRICT"), nullable=True)
    is_active = Column(Boolean, default=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CadEntity(Base):
    __tablename__ = "cad_entities"
    id = Column(String, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True)
    handle = Column(String, index=True)
    entity_type = Column(String)
    layer_name = Column(String, nullable=True)
    bbox = Column(BoxType, nullable=True)
    properties = Column(JSONB, nullable=True)
    embedding = Column(Vector(1024), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        Index("idx_cad_entities_bbox", bbox, postgresql_using="gist"),
        Index("idx_cad_entities_session_handle", session_id, handle),
    )


class ReviewResult(Base):
    __tablename__ = "review_results"
    id = Column(String, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True)
    target_handle = Column(String)
    violation_type = Column(String)
    violation_level = Column(String, default="WARNING", index=True)
    reference_chunk_id = Column(Integer, ForeignKey("document_chunks.id", ondelete="SET NULL"), nullable=True)
    description = Column(Text, nullable=True)
    action = Column(String, nullable=True, default="")          # PendingFix.action
    proposed_fix = Column(Text, nullable=True)                  # JSON 직렬화 문자열 (구 auto_fix_json)
    status = Column(String, default="PENDING", index=True)      # PENDING / CONFIRMED / APPLIED / REJECTED
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
