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
        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
        region_name=settings.AWS_REGION
    )

async def cleanup_expired_s3_objects():
    """만료된 CAD 원본·분석 결과 파기 로직 (3일 TTL).

    대상 경로 패턴:
      - {org_id}/{device_id}/cad/raw/…
      - {org_id}/{device_id}/cad/analyzed/…

    S3는 prefix 단위 listing만 지원하므로 전체 목록을 스캔 후
    경로에 '/cad/' 가 포함된 객체만 필터링합니다.
    """
    s3 = get_s3_client()
    bucket = settings.AWS_S3_BUCKET_NAME
    threshold = datetime.now(timezone.utc) - timedelta(days=3)

    expired = []
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket):
        for obj in page.get("Contents", []):
            key: str = obj["Key"]
            # /cad/raw/ 또는 /cad/analyzed/ 경로만 삭제 대상
            if "/cad/raw/" in key or "/cad/analyzed/" in key:
                if obj["LastModified"] < threshold:
                    expired.append({"Key": key})

    if expired:
        # delete_objects 는 최대 1000개씩 처리
        for i in range(0, len(expired), 1000):
            s3.delete_objects(
                Bucket=bucket,
                Delete={"Objects": expired[i:i + 1000]},
            )
        return len(expired)
    return 0