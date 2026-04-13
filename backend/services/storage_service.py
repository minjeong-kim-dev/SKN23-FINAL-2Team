"""
File    : backend/services/storage_service.py
Author  : 김지우
Create  : 2026-04-13
Description : 스케줄러를 활용한 임시 시방서 자동 삭제

Modification History :
    - 2026-04-13 (김지우) : 스케줄러를 활용한 임시 시방서 자동 삭제
"""
import boto3
from datetime import datetime, timedelta, timezone
from backend.core.config import settings

def get_s3_client():
    return boto3.client(
        "s3",
        aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY.get_secret_value(),
        region_name=settings.AWS_REGION
    )

async def cleanup_expired_s3_objects():
    """만료된 임시 시방서 파기 로직"""
    s3 = get_s3_client()

    prefix = settings.S3_PREFIX_TEMP 
    
    response = s3.list_objects_v2(Bucket=settings.AWS_S3_BUCKET_NAME, Prefix=prefix)
    objects = response.get("Contents", [])
    
    # 24시간 기준 계산 (UTC 기준) : 데이터 정합성 떄문에 한국시간으로 사용 안하는거임.
    threshold = datetime.now(timezone.utc) - timedelta(hours=24)
    
    expired = [
        {"Key": obj["Key"]} for obj in objects
        if obj["LastModified"] < threshold
    ]
    
    if expired:
        s3.delete_objects(
            Bucket=settings.AWS_S3_BUCKET_NAME,
            Delete={"Objects": expired}
        )
        return len(expired)
    return 0