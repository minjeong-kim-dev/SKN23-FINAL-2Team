"""
File    : backend/api/routers/document_api.py
Author  : 김지우
Create  : 2026-04-07
Description : 임시 시방서 업로드 및 검색 API 라우터

Modification History :
    - 2026-04-07 (김지우) : 초기 구조 생성
"""
import boto3
from fastapi import APIRouter, UploadFile, File, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.core.config import settings
from backend.core.database import get_db
from backend.services import document_service

router = APIRouter()

# 1. 일꾼 세팅: S3 클라이언트 초기화
s3_client = boto3.client(
    's3',
    aws_access_key_id=settings.AWS_ACCESS_KEY,
    aws_secret_access_key=settings.AWS_SECRET_KEY
)

# 2. 보조 함수: 실제 S3로 파일을 쏘는 로직
def upload_file_to_s3(file_obj, bucket, key):
    # file_obj.file을 넘겨야 실제 바이너리 데이터가 올라갑니다.
    s3_client.upload_fileobj(file_obj.file, bucket, key)
    return f"s3://{bucket}/{key}"

# 3. 메인 문: C#에서 호출하는 엔드포인트
@router.post("/upload/temp")
async def upload_temp_document(
    user_id: str, 
    project_id: str, 
    session_id: str, 
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    try:
        # [STEP 1] S3에 저장할 고유 경로(Key) 생성
        # 예: temp/user123/시방서_A.pdf
        s3_key = f"temp/{user_id}/{file.filename}"
        
        # [STEP 2] 실제 S3 업로드 수행 (1번 파트 해결!)
        storage_url = upload_file_to_s3(file, settings.S3_BUCKET_NAME, s3_key)
        
        # [STEP 3] DB에 기록 (DBeaver에서 보던 그 데이터 삽입)
        doc_id = document_service.create_temp_document(
            db=db,
            user_id=user_id,
            project_id=project_id,
            session_id=session_id,
            file_name=file.filename,
            storage_url=storage_url # 여기서 실제 S3 주소가 DB로 들어감
        )
        
        return {
            "status": "success",
            "document_id": doc_id,
            "s3_url": storage_url
        }

    except Exception as e:
        # 에러 발생 시 로그를 남기고 500 에러 반환
        print(f"Upload Error: {str(e)}")
        raise HTTPException(status_code=500, detail="서버 내부 업로드 처리 중 오류 발생")