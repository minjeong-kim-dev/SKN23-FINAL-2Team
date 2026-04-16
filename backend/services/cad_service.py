# Redis(캐시) + S3(영구저장) 로직 통합 (비즈니스)
# backend/services/cad_service.py
import json
from backend.core.redis_client import get_redis_client

class CadDataService:
    def __init__(self):
        self.redis = get_redis_client()
        self.ttl = 7200 # 2시간 만료

    async def process_and_cache(self, session_id: str, drawing_data: dict):
        # 1. Redis 캐싱 (실시간 분석용)
        cache_key = f"drawing:{session_id}"
        await self.redis.setex(cache_key, self.ttl, json.dumps(drawing_data))
        
        # 2. S3 영구 저장 (학습 데이터셋 FT-01용)
        # TODO: s3_client.upload_dict(drawing_data, f"raw/{session_id}.json")
        
        return True

cad_service = CadDataService()