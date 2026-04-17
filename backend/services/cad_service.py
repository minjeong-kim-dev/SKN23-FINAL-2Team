import json
import boto3
from botocore.exceptions import NoCredentialsError
from backend.core.config import settings
from backend.core.redis_client import get_redis_client

class CadDataService:
    def __init__(self):
        self.redis = get_redis_client()
        self.ttl = 7200  # 2시간
        # S3 클라이언트 초기화
        self.s3 = boto3.client(
            's3',
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            region_name=settings.AWS_REGION
        )

    async def process_and_cache(self, session_id: str, drawing_data: dict):
        # 1. Redis 캐싱 (기존 로직)
        cache_key = f"drawing:{session_id}"
        await self.redis.setex(cache_key, self.ttl, json.dumps(drawing_data))
        
        # 2. S3 영구 저장 (FT-01 데이터셋 구축)
        try:
            s3_path = f"raw/{session_id}.json"
            self.s3.put_object(
                Bucket=settings.S3_BUCKET_NAME,
                Key=s3_path,
                Body=json.dumps(drawing_data, ensure_ascii=False),
                ContentType='application/json'
            )
            print(f"[S3] 도면 데이터 저장 완료: {s3_path}")
        except Exception as e:
            print(f"[S3] 저장 실패: {str(e)}")
        
        return True

cad_service = CadDataService()