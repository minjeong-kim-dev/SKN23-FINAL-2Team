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
    - 2026-04-06 (김지우) : 초기 구조 생성
    - 2026-04-07 (김지우) : DB 구조에 따른 코드 수정
"""
from sqlalchemy.orm import Session
from sqlalchemy import text
import json
from typing import List, Dict, Any

def create_temp_document(
    db: Session, 
    org_id: str, 
    device_id: str, 
    file_name: str, 
    storage_url: str, 
    comment: str, 
    retention_months: int # UI의 '파일 보관 기간'에서 선택된 개월 수 (예: 1, 3, 6)
):
    """
    사용자가 UI에서 입력한 코멘트와 보관 기간을 적용하여 임시 문서를 생성합니다.
    """
    # SQL의 INTERVAL을 동적으로 설정하여 만료일 계산 : 파일 보관기간 설정에 따른 자동삭제 기능
    query = text("""
        INSERT INTO temp_documents (
            org_id, device_id, file_name, storage_type, storage_url, 
            comment, status, expires_at
        )
        VALUES (
            :org_id, :device_id, :file_name, 's3', :storage_url, 
            :comment, 'pending', NOW() + (:months || ' month')::INTERVAL
        )
        RETURNING id
    """)
    
    result = db.execute(query, {
        "org_id": org_id,
        "device_id": device_id,
        "file_name": file_name,
        "storage_url": storage_url,
        "comment": comment,
        "months": retention_months # UI에서 넘어온 숫자 (1, 3, 6 등)
    })
    db.commit()
    return result.fetchone()[0]

def insert_document_chunk(
    db: Session, 
    doc_id: str, 
    content: str, 
    dense_vec: List[float], 
    sparse_vec: Dict[str, float], 
    is_temp: bool,
    chunk_index: int = 0
):
    """
    하이브리드 임베딩 데이터를 저장합니다. 
    is_temp 값에 따라 전역(document_chunks) 또는 임시(temp_document_chunks) 테이블로 분기합니다.
    """
    # 테이블 및 컬럼명 설정
    table_name = "temp_document_chunks" if is_temp else "document_chunks"
    id_column = "temp_document_id" if is_temp else "document_id"
    
    # pgvector는 리스트를 문자열 '[0.1, 0.2...]' 형태로 받거나 캐스팅이 필요함
    query = text(f"""
        INSERT INTO {table_name} ({id_column}, chunk_index, content, dense_embedding, sparse_embedding)
        VALUES (:doc_id, :chunk_index, :content, :dense_vec, :sparse_vec)
    """)
    
    db.execute(query, {
        "doc_id": doc_id,
        "chunk_index": chunk_index,
        "content": content,
        "dense_vec": str(dense_vec), 
        "sparse_vec": json.dumps(sparse_vec)
    })
    db.commit()

def update_document_status(db: Session, doc_id: str, status: str, is_temp: bool = True):
    """
    임베딩 완료 후 문서의 상태를 'ready' 등으로 업데이트합니다.
    """
    table = "temp_documents" if is_temp else "documents_s3"
    query = text(f"UPDATE {table} SET status = :status WHERE id = :doc_id")
    db.execute(query, {"status": status, "doc_id": doc_id})
    db.commit()


def get_temp_documents_list(db: Session, org_id: str):
    """
    시방서 관리 탭에 표시할 해당 기업의 임시 문서 목록을 가져옵니다.
    """
    query = text("""
        SELECT 
            file_name, 
            comment, 
            created_at as reg_date, 
            expires_at as delete_date 
        FROM temp_documents 
        WHERE org_id = :org_id 
        ORDER BY created_at DESC
    """)
    
    result = db.execute(query, {"org_id": org_id})
    return result.fetchall()