"""
File    : backend/api/routers/document_api.py
Author  : 김지우
Create  : 2026-04-07
Description : 임시 문서 업로드 및 저장 API 라우터
            - 요청을 받아 검증하고 S3에 업로드
            - RunPod 서버리스를 호출하여 파싱 및 임베딩
            - 결과를 메인 DB(pgvector)에 저장

Modification History :
    - 2026-04-06 (김지우) : 초기 구조 생성
    - 2026-04-07 (김지우) : DB 구조에 따른 코드 수정
    - 2026-04-08 (양창일) : boto3 지연 로딩 및 S3 설정 키 참조 정리
    - 2026-04-13 (김지우) : 파일명 표준화, RunPod 서버리스 연동 및 pgvector 통합
"""

import uuid
import datetime
import httpx

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from backend.core.config import settings
from backend.core.database import get_db
from backend.services import document_service

router = APIRouter()

# 동적 모듈 로딩 : 실제 업로드 요청이 들어왔을때만 로드 (메모리 절약)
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
        # SecretStr 타입인 경우 .get_secret_value() 호출이 필요할 수 있습니다. 
        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY, 
        region_name=settings.AWS_REGION,
    )
    
    # S3 업로드 실행
    s3_client.upload_fileobj(file_obj.file, bucket, key)
    return f"s3://{bucket}/{key}"


@router.post("/upload/temp")
async def upload_temp_document(
    org_id: str = Form(...),
    device_id: str = Form(...),
    domain_type: str = Form(...),
    category: str = Form(...),
    comment: str | None = Form(None),
    retention_months: int = Form(1),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    try:
        # 1. 파일명 표준화
        date_str = datetime.datetime.now().strftime("%Y%m%d")
        original_name = file.filename.split('.')[0]
        safe_filename = f"{domain_type}_{category}_{original_name}_{date_str}.pdf"
        
        # 2. S3 저장 (RunPod 접근을 위해 HTTPS URL이 필요한 경우를 대비해 리턴값 확인 필요)
        s3_key = f"temp/{org_id}/{safe_filename}"
        storage_url = upload_file_to_s3(file, settings.AWS_S3_BUCKET_NAME, s3_key)

        # 3. DB 메타데이터 저장
        doc_id = document_service.create_temp_document(
            db=db,
            org_id=org_id,
            device_id=device_id,
            file_name=safe_filename,
            storage_url=storage_url,
            comment=comment,
            retention_months=retention_months,
        )

        # 4. RunPod 서버리스 API 호출
        async with httpx.AsyncClient(timeout=300.0) as client:
            response = await client.post(
                f"https://api.runpod.ai/v2/{settings.RUNPOD_ENDPOINT_ID}/runsync",
                headers={"Authorization": f"Bearer {settings.RUNPOD_API_KEY}"},
                json={
                    "input": {
                        "task": "process_document",
                        "file_url": storage_url,
                        "doc_name": safe_filename,
                        "org_id": org_id
                    }
                }
            )
            
            if response.status_code != 200:
                raise HTTPException(status_code=500, detail="런팟 서버리스 호출에 실패했습니다.")
            
            result = response.json()
            if result.get("status") != "COMPLETED":
                raise HTTPException(status_code=500, detail="런팟 워커 처리 중 오류가 발생했습니다.")
            
            chunks_data = result["output"].get("chunks", [])

        # 5. 최종 데이터 저장 (org_id를 추가로 전달하여 chunks 테이블 격리 보장)
        document_service.save_document_chunks(
            db=db, 
            document_id=doc_id, 
            org_id=org_id, # 추가된 인자
            chunks=chunks_data
        )

        return {
            "status": "success",
            "document_id": doc_id,
            "filename": safe_filename,
            "chunk_count": len(chunks_data)
        }


    except HTTPException:
        raise
    except Exception as exc:
        print(f"Upload Error: {str(exc)}")
        raise HTTPException(
            status_code=500,
            detail="An error occurred while processing the uploaded document.",
        ) from exc