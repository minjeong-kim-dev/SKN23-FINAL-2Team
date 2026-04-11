"""
File    : backend/api/routers/document_api.py
Author  : 김지우
Create  : 2026-04-07
Description : 임시 문서 업로드 및 저장 API 라우터
            - 요청을 받아 검증하고 S3에 업로드

Modification History :
    - 2026-04-06 (김지우) : 초기 구조 생성
    - 2026-04-07 (김지우) : DB 구조에 따른 코드 수정
    - 2026-04-08 (양창일) : boto3 지연 로딩 및 S3 설정 키 참조 정리
"""

import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from backend.core.config import settings
from backend.core.database import get_db
from backend.services import document_service

router = APIRouter()

# 동적 모듈 로딩 : 실제 업로드 요청이 들어왔을때만 로드
def upload_file_to_s3(file_obj: UploadFile, bucket: str, key: str) -> str:
    if not (
        settings.AWS_ACCESS_KEY_ID
        and settings.AWS_SECRET_ACCESS_KEY
        and settings.AWS_S3_BUCKET_NAME
    ):
        raise HTTPException(
            status_code=503,
            detail=(
                "S3 is not configured. Set AWS_ACCESS_KEY_ID, "
                "AWS_SECRET_ACCESS_KEY, and AWS_S3_BUCKET_NAME."
            ),
        )
    try:
        import boto3
    except ModuleNotFoundError as exc:
        raise HTTPException(
            status_code=503,
            detail="boto3 is not installed. Document upload is temporarily unavailable.",
        ) from exc

    s3_client = boto3.client(
        "s3",
        aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        region_name=settings.AWS_REGION,
    )
    s3_client.upload_fileobj(file_obj.file, bucket, key)
    return f"s3://{bucket}/{key}"


@router.post("/upload/temp")
async def upload_temp_document(
    org_id: str = Form(...),
    device_id: str = Form(...),
    comment: str | None = Form(None),
    retention_months: int = Form(1),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    try:
        unique_filename = f"{uuid.uuid4()}_{file.filename}"   # 고유 파일 생성명 (uuid + 파일명)
        s3_key = f"temp/{org_id}/{unique_filename}"   # S3 저장 경로 (temp/org_id/unique_filename)
        storage_url = upload_file_to_s3(file, settings.AWS_S3_BUCKET_NAME, s3_key)

        doc_id = document_service.create_temp_document(
            db=db,
            org_id=org_id,
            device_id=device_id,
            file_name=file.filename,
            storage_url=storage_url,
            comment=comment,
            retention_months=retention_months,
        )

        return {
            "status": "success",
            "document_id": doc_id,
            "message": f"{retention_months} month retention applied.",
        }
    except HTTPException:
        raise
    except Exception as exc:
        print(f"Upload Error: {str(exc)}")
        raise HTTPException(
            status_code=500,
            detail="An error occurred while processing the uploaded document.",
        ) from exc
