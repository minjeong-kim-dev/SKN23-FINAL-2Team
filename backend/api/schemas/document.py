"""
File : backend/api/schemas/document.py
Author : 송주엽
Create : 2026-04-03
Description : 문서 인덱싱 API 스키마 (DOC-01 ~ DOC-03)

담당 : 송주엽
"""

from pydantic import BaseModel
import uuid


class DocIndexRequest(BaseModel):
    session_id: uuid.UUID
    filename: str
    content_base64: str   # PDF/DWG 바이너리를 base64 인코딩하여 전송


class DocIndexResponse(BaseModel):
    session_id: uuid.UUID
    chunk_count: int
    status: str           # "indexed" | "processing" | "error"
