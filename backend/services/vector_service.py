"""
File    : backend/services/vector_service.py
Author  : 김지우
Description : 임시 및 영구 시방서 테이블 검색 로직
"""
from sqlalchemy import select
from sqlalchemy.orm import Session
from backend.models.schema import TempDocumentChunk, DocumentChunk # 영구 테이블 추가
from sentence_transformers import SentenceTransformer

embedding_model = SentenceTransformer("BAAI/bge-m3")

async def get_embedding(text: str) -> list[float]:
    vector = embedding_model.encode(text)
    return vector.tolist()

# 1. 임시 시방서 검색 (사용자 업로드용)
def search_temp_chunks(db: Session, query_vector: list, spec_guid: str, org_id: str, limit: int = 5):
    query = (
        select(TempDocumentChunk)
        .where(TempDocumentChunk.org_id == org_id)
        .where(TempDocumentChunk.temp_document_id == spec_guid)
        .order_by(TempDocumentChunk.dense_embedding.cosine_distance(query_vector))
        .limit(limit)
    )
    return db.execute(query).scalars().all()

# 2. 영구 시방서 검색 (관리자 업로드/국가 표준용)
def search_permanent_chunks(db: Session, query_vector: list, spec_guid: str, limit: int = 5):
    # 국가 표준은 모든 조직이 공유할 수도 있으므로 org_id 필터는 상황에 따라 뺍니다.
    query = (
        select(DocumentChunk)
        .where(DocumentChunk.document_id == spec_guid)
        .order_by(DocumentChunk.dense_embedding.cosine_distance(query_vector))
        .limit(limit)
    )
    return db.execute(query).scalars().all()