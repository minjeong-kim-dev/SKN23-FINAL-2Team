"""
File : backend/api/routes/reports.py
Author : 김다빈
Create : 2026-04-03
Description : 리포트 생성 API (REP-01 PDF, REP-02 Excel)

담당 : 김다빈
"""

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from backend.core.database import get_session
import uuid

router = APIRouter()


@router.get("/reports/{session_id}/pdf")
async def export_pdf(session_id: uuid.UUID, db: AsyncSession = Depends(get_session)):
    """
    검토 결과를 PDF로 내보낸다 (REP-01).
    TODO(김다빈): reportlab / WeasyPrint로 PDF 생성
    """
    raise NotImplementedError("PDF export — TODO(김다빈)")


@router.get("/reports/{session_id}/excel")
async def export_excel(session_id: uuid.UUID, db: AsyncSession = Depends(get_session)):
    """
    검토 결과를 Excel로 내보낸다 (REP-02).
    TODO(김다빈): openpyxl로 Excel 생성
    """
    raise NotImplementedError("Excel export — TODO(김다빈)")
