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

    async def cache_drawing(self, session_id: str, drawing_data: dict):
        """Redis에 도면 데이터를 즉시 캐싱합니다 (동기 응답 전 호출)."""
        cache_key = f"drawing:{session_id}"
        await self.redis.setex(cache_key, self.ttl, json.dumps(drawing_data))

    def save_to_s3(
        self,
        session_id: str,
        drawing_data: dict,
        org_id: str = "",
        device_id: str = "",
    ):
        """S3에 도면 원본 데이터를 저장합니다 (백그라운드 호출용).

        경로: {org_id}/{device_id}/cad/raw/{session_id}.json
        org_id / device_id 가 없으면 legacy 경로(raw/{session_id}.json)로 폴백.
        """
        try:
            if org_id and device_id:
                s3_path = f"{org_id}/{device_id}/cad/raw/{session_id}.json"
            else:
                s3_path = f"raw/{session_id}.json"

            self.s3.put_object(
                Bucket=settings.AWS_S3_BUCKET_NAME,
                Key=s3_path,
                Body=json.dumps(drawing_data, ensure_ascii=False),
                ContentType="application/json",
            )
            print(f"[S3] 도면 원본 저장 완료: {s3_path}")
        except Exception as e:
            print(f"[S3] 저장 실패: {str(e)}")

    async def process_and_cache(self, session_id: str, drawing_data: dict):
        """하위 호환용 — Redis + S3 순차 처리."""
        await self.cache_drawing(session_id, drawing_data)
        self.save_to_s3(session_id, drawing_data)
        return True

    async def get_drawing_data(self, session_id: str) -> dict:
        """Redis에서 캐시된 도면 데이터 조회. 없으면 빈 dict 반환."""
        try:
            cache_key = f"drawing:{session_id}"
            cached = await self.redis.get(cache_key)
            if cached:
                return json.loads(cached)
        except Exception as e:
            print(f"[Redis] 도면 데이터 조회 실패: {str(e)}")
        return {}

cad_service = CadDataService()