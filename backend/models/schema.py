"""
File    : backend/models/schema.py
Author  : 김지우
Description : Cadence AI Agent 전체 시스템 데이터베이스 모델 (ERD 완벽 반영) (SQLAlchemy ORM)
"""
from sqlalchemy import Column, String, Integer, Boolean, ForeignKey, Text, DateTime, JSON
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from pgvector.sqlalchemy import Vector
from backend.core.database import Base

from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import Index

# ==========================================
# 1. 시스템 관리자 및 조직 (Organization)
# ==========================================
class SystemAdmin(Base):
    __tablename__ = "system_admins"
    id = Column(String, primary_key=True, index=True)
    email = Column(String, unique=True, index=True)
    password_hash = Column(String)
    role = Column(String)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class Organization(Base):
    __tablename__ = "organizations"
    id = Column(String, primary_key=True, index=True)
    company_name = Column(String)
    admin_email = Column(String)
    password_hash = Column(String)
    plan = Column(String)
    max_seats = Column(Integer)
    daily_request_limit = Column(Integer)
    business_reg_number = Column(String)
    business_reg_s3_url = Column(String)
    verification_status = Column(String)
    verified_by = Column(String)
    verified_at = Column(DateTime(timezone=True), nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

# ==========================================
# 2. 라이선스 및 디바이스 (License & Device)
# ==========================================
class License(Base):
    __tablename__ = "licenses"
    id = Column(String, primary_key=True, index=True)
    org_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"))
    api_key = Column(String, unique=True, index=True)
    status = Column(String)
    starts_at = Column(DateTime(timezone=True))
    expires_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class Device(Base):
    __tablename__ = "devices"
    id = Column(String, primary_key=True, index=True)
    license_id = Column(String, ForeignKey("licenses.id", ondelete="CASCADE"))
    machine_id = Column(String, unique=True)
    hostname = Column(String)
    os_user = Column(String)
    display_name = Column(String)
    is_active = Column(Boolean, default=True)
    first_seen = Column(DateTime(timezone=True), server_default=func.now())
    last_seen = Column(DateTime(timezone=True), onupdate=func.now())

# ==========================================
# 3. 결제 및 API 사용량 (Billing & Logs)
# ==========================================
class Payment(Base):
    __tablename__ = "payments"
    id = Column(String, primary_key=True, index=True)
    org_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"))
    plan_name = Column(String)
    seats = Column(Integer)
    amount = Column(Integer)
    payment_method = Column(String)
    pg_provider = Column(String)
    pg_transaction_id = Column(String)
    status = Column(String)
    generated_license_id = Column(String, nullable=True)
    billing_period_start = Column(DateTime(timezone=True))
    billing_period_end = Column(DateTime(timezone=True))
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
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

# ==========================================
# 4. 채팅 세션 및 메시지 (Chatbot Agent)
# ==========================================
class ChatSession(Base):
    __tablename__ = "chat_sessions"
    id = Column(String, primary_key=True, index=True)
    device_id = Column(String, ForeignKey("devices.id", ondelete="CASCADE"))
    domain_type = Column(String)
    session_title = Column(String)
    context_state = Column(JSON, nullable=True)
    langgraph_thread_id = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=True)

class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id = Column(String, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("chat_sessions.id", ondelete="CASCADE"))
    role = Column(String) # user, assistant, tool
    content = Column(Text)
    tool_calls = Column(JSON, nullable=True)
    active_object_ids = Column(JSON, nullable=True)
    token_count = Column(Integer, default=0)
    agent_name = Column(String, nullable=True)
    tool_call_id = Column(String, nullable=True)
    approval_status = Column(String, nullable=True)
    metadata_ = Column("metadata", JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

# ==========================================
# 5. RAG 문서 및 벡터 저장소 (Temp & Permanent)
# ==========================================

class TempDocument(Base):
    __tablename__ = "temp_documents"
    id = Column(String, primary_key=True, index=True)
    org_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"))
    device_id = Column(String, ForeignKey("devices.id", ondelete="CASCADE"))
    file_name = Column(String)
    temp_s3_url = Column(String)
    comment = Column(Text, nullable=True)
    status = Column(String, default="PROCESSING")
    expires_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class TempDocumentChunk(Base):
    __tablename__ = "temp_document_chunks"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    temp_document_id = Column(String, ForeignKey("temp_documents.id", ondelete="CASCADE"))
    
    # 조직 참조 외래키 추가 (이건 유지)
    org_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    
    chunk_index = Column(Integer)
    content = Column(Text)
    
    sparse_embedding = Column(JSONB, nullable=True) 
    dense_embedding = Column(Vector(1024))
    domain = Column(String)
    category = Column(String)
    doc_name = Column(String)
    effective_date = Column(DateTime, nullable=True)
    section_id = Column(String)
    chunk_type = Column(String)

    __table_args__ = (
        Index('ix_temp_chunks_sparse_gin', sparse_embedding, postgresql_using='gin'),
        Index('ix_temp_chunks_embedding_hnsw', dense_embedding, 
              postgresql_using='hnsw', 
              postgresql_with={'m': 16, 'ef_construction': 64}, 
              postgresql_ops={'dense_embedding': 'vector_cosine_ops'}),
    )

class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(String, ForeignKey("documents_s3.id", ondelete="CASCADE"))
    chunk_index = Column(Integer)
    content = Column(Text)
    
    sparse_embedding = Column(JSONB, nullable=True) 
    dense_embedding = Column(Vector(1024))
    domain = Column(String)
    category = Column(String)
    doc_name = Column(String)
    effective_date = Column(DateTime, nullable=True)
    section_id = Column(String)
    chunk_type = Column(String)

    __table_args__ = (
        Index('ix_perm_chunks_sparse_gin', sparse_embedding, postgresql_using='gin'),
        Index('ix_perm_chunks_embedding_hnsw', dense_embedding, 
              postgresql_using='hnsw', 
              postgresql_with={'m': 16, 'ef_construction': 64}, 
              postgresql_ops={'dense_embedding': 'vector_cosine_ops'}),
    )
# ==========================================
# 6. 표준화 및 매핑 룰 (Standards & Rules)
# ==========================================
class StandardTerm(Base):
    __tablename__ = "standard_terms"
    id = Column(String, primary_key=True, index=True)
    domain_type = Column(String)
    category = Column(String)
    standard_name = Column(String)
    aliases = Column(JSON, nullable=True)
    unit_type = Column(String)
    legal_reference = Column(String)
    description = Column(Text)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

class MappingRule(Base):
    __tablename__ = "mapping_rules"
    id = Column(String, primary_key=True, index=True)
    org_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"))
    domain_type = Column(String)
    rule_type = Column(String)
    source_key = Column(String)
    style_config = Column(JSON, nullable=True)
    standard_term_id = Column(String, ForeignKey("standard_terms.id", ondelete="SET NULL"), nullable=True)
    is_active = Column(Boolean, default=True)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())