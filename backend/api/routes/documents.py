"""
File : backend/api/routes/documents.py
Author : 송주엽
Create : 2026-04-03
Description : 문서 인덱싱 API (API-02, DOC-01 ~ DOC-03)

담당 : 송주엽 (PDF/사양서 파싱), 송주엽 (pgvector 임베딩 저장)
"""

from fastapi import APIRouter, Depends, UploadFile, File, Form
from sqlalchemy.ext.asyncio import AsyncSession
from backend.core.database import get_session
from backend.api.schemas.document import DocIndexResponse
import uuid

router = APIRouter()


@router.post("/doc-index", response_model=DocIndexResponse)
async def index_document(
    session_id: uuid.UUID = Form(...),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_session),
):
    """
    PDF / DWG 파일을 업로드하면 청킹 후 pgvector에 저장한다.

    TODO(송주엽): PyMuPDF로 PDF 파싱, 500자 청킹
    TODO(송주엽): 임베딩 생성 후 Regulation 테이블에 upsert
    """
    content = await file.read()
    # 임시 stub — 실제 구현으로 교체 필요
    return DocIndexResponse(
        session_id=session_id,
        chunk_count=0,
        status="stub",
    )


@router.post("/session-index-spec", response_model=DocIndexResponse)
async def index_spec_document(
    session_id: uuid.UUID = Form(...),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_session),
):
    """
    사양서(시방서) PDF 임시 색인 — 세션 단위 In-Memory 처리 (DOC-03).
    TODO(송주엽): 메모리 벡터 저장소(FAISS)에 임시 색인
    """
    content = await file.read()
    return DocIndexResponse(session_id=session_id, chunk_count=0, status="stub")
