"""
File    : backend/services/document_service.py
Author  : 김지우
Create  : 2026-04-07
Description :
    문서(정규/임시) 및 텍스트 청크의 데이터베이스 입출력(CRUD) 로직을 담당합니다.
    - 유료 회원의 임시 시방서 등록 및 S3 경로 관리
    - PostgreSQL INTERVAL을 활용한 임시 문서의 1개월 자동 파기(Expiration) 설정
    - 다형성 참조(Polymorphic Reference)를 위한 document_chunks의 메타데이터 기반 출처 기록
    - 대규모 벡터 데이터(embedding) 및 텍스트 조각의 트랜잭션 처리

Modification History :
    - 2026-04-07 (김지우) : 초기 구조 생성
"""
from sqlalchemy.orm import Session
from sqlalchemy import text
import json

def create_temp_document(db: Session, user_id: str, project_id: str, session_id: str, file_name: str, storage_url: str):
    # 1개월 뒤 자동 만료 처리 (PostgreSQL INTERVAL)
    query = text("""
        INSERT INTO temp_documents (user_id, project_id, session_id, file_name, storage_type, storage_url, expires_at)
        VALUES (:user_id, :project_id, :session_id, :file_name, 's3', :storage_url, NOW() + INTERVAL '1 month')
        RETURNING id
    """)
    
    result = db.execute(query, {
        "user_id": user_id,
        "project_id": project_id,
        "session_id": session_id,
        "file_name": file_name,
        "storage_url": storage_url
    })
    db.commit()
    return result.fetchone()[0]

def insert_document_chunk(db: Session, doc_id: str, chunk_text: str, vector_data: list, is_temp: bool):
    # 물리적 외래키 대체용 출처 테이블 기록
    source_table = "temp_documents" if is_temp else "documents"
    metadata = {
        "source_table": source_table
    }
    
    query = text("""
        INSERT INTO document_chunks (document_id, content, metadata, embedding)
        VALUES (:doc_id, :content, :metadata, :embedding)
    """)
    
    db.execute(query, {
        "doc_id": doc_id,
        "content": chunk_text,
        "metadata": json.dumps(metadata),
        "embedding": str(vector_data)
    })
    db.commit()