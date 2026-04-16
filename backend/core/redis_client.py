#Redis 인스턴스 및 공통 캐시 로직 (인프라)   
#backend/core/redis.py
import redis.asyncio as redis
from backend.core.config import settings

# Redis 커넥션 풀 설정
redis_pool = redis.ConnectionPool.from_url(
    settings.REDIS_URL, 
    decode_responses=True
)

def get_redis_client():
    return redis.Redis(connection_pool=redis_pool)