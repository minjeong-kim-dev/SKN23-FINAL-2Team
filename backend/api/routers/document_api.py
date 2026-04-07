"""
File    : backend/api/routers/document_api.py
Author  : 김지우
Create  : 2026-04-07
Description : 임시 시방서 업로드 및 검색 API 라우터

Modification History :
    - 2026-04-06 (김지우) : 초기 구조 생성
    - 2026-04-07 (김지우) : DB 구조에 따른 코드 수정
"""
import boto3
import uuid
from fastapi import APIRouter, UploadFile, File, Form, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.core.config import settings
from backend.core.database import get_db
from backend.services import document_service

router = APIRouter()

s3_client = boto3.client(
    's3',
    aws_access_key_id=settings.AWS_ACCESS_KEY,
    aws_secret_access_key=settings.AWS_SECRET_KEY
)

def upload_file_to_s3(file_obj, bucket, key):
    s3_client.upload_fileobj(file_obj.file, bucket, key)
    return f"s3://{bucket}/{key}"

@router.post("/upload/temp")
async def upload_temp_document(
    org_id: str = Form(...),            # 기업 식별자
    device_id: str = Form(...),         # 등록 기기 식별자
    comment: str = Form(None),          # UI의 '파일 코멘트'
    retention_months: int = Form(1),    # UI의 '파일 보관 기간' (기본 1개월)
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    try:
        # [STEP 1] 파일명 충돌 방지를 위한 고유 S3 Key 생성
        # 예: temp/org_uuid/uuid_파일명.pdf
        unique_filename = f"{uuid.uuid4()}_{file.filename}"
        s3_key = f"temp/{org_id}/{unique_filename}"
        
        # [STEP 2] S3 업로드
        storage_url = upload_file_to_s3(file, settings.S3_BUCKET_NAME, s3_key)
        
        # [STEP 3] DB 기록 (수정된 document_service 호출)
        doc_id = document_service.create_temp_document(
            db=db,
            org_id=org_id,
            device_id=device_id,
            file_name=file.filename,
            storage_url=storage_url,
            comment=comment,
            retention_months=retention_months
        )
        
        return {
            "status": "success",
            "document_id": doc_id,
            "message": f"{retention_months}개월 동안 보관됩니다."
        }

    except Exception as e:
        print(f"Upload Error: {str(e)}")
        raise HTTPException(status_code=500, detail="시방서 처리 중 서버 오류가 발생했습니다.")