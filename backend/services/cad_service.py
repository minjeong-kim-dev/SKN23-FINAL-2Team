import json
import logging
from backend.core.redis_client import get_redis_client

from backend.utils.s3_manager import S3Manager

logger = logging.getLogger(__name__)


class CadDataService:
    HOT_TTL = 1800
    PATH_TTL = 259200

    def __init__(self):
        self.redis = get_redis_client()
        self.s3_manager = S3Manager()

    async def cache_drawing(
        self,
        session_id: str,
        drawing_data: dict,
        s3_path: str = "",
    ):
        """
        Redis에 두 종류의 키를 저장합니다:
          drawing:{session_id}      → 전체 JSON  (HOT_TTL)
          drawing_path:{session_id} → S3 경로    (PATH_TTL)
        """
        pipe = self.redis.pipeline()
        pipe.setex(f"drawing:{session_id}", self.HOT_TTL, json.dumps(drawing_data, ensure_ascii=False))
        if s3_path:
            pipe.setex(f"drawing_path:{session_id}", self.PATH_TTL, s3_path)
        await pipe.execute()

    async def save_to_s3(self, session_id: str, drawing_data: dict, org_id: str = "unknown", device_id: str = "unknown") -> str:
        try:
            s3_key = self.s3_manager.get_s3_key(
                data_type="raw",
                org_id=org_id,
                device_id=device_id,
                uuid=session_id,
            )
            await self.s3_manager.upload_json_async(s3_key, drawing_data, use_kms=False)
            s3_uri = f"s3://{self.s3_manager.bucket_name}/{s3_key}"
            logger.info(f"[CadDataService] 도면 원본 저장 완료: {s3_uri}")
            return s3_uri
        except Exception as e:
            logger.error(f"[CadDataService] S3 저장 실패: {str(e)}")
            return ""

    async def process_and_cache(self, session_id: str, drawing_data: dict, org_id: str = "", device_id: str = ""):
        s3_path = await self.save_to_s3(session_id, drawing_data, org_id, device_id)
        await self.cache_drawing(session_id, drawing_data, s3_path=s3_path)
        return True

    async def get_drawing_data(self, session_id: str) -> dict:
        try:
            cached = await self.redis.get(f"drawing:{session_id}")
            if cached:
                return json.loads(cached)
        except Exception as e:
            logger.warning(f"[Redis] 핫캐시 조회 실패: {e}")

        try:
            s3_uri = await self.redis.get(f"drawing_path:{session_id}")
            if s3_uri:
                s3_uri_str = s3_uri.decode() if isinstance(s3_uri, bytes) else s3_uri
                s3_key = s3_uri_str.replace(f"s3://{self.s3_manager.bucket_name}/", "")
                drawing_data = await self.s3_manager.download_json_async(s3_key)
                if drawing_data:
                    logger.info(f"[S3] 핫캐시 miss → S3 복구 성공: {s3_key}")
                    await self.cache_drawing(session_id, drawing_data, s3_path=s3_uri_str)
                    return drawing_data
        except Exception as e:
            logger.warning(f"[S3] 폴백 조회 실패: {e}")

        logger.warning(f"[CadService] session_id={session_id} 도면 데이터 없음")
        return {}


cad_service = CadDataService()
