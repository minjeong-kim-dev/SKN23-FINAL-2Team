#Redis 인스턴스 및 공통 캐시 로직 (인프라)
#backend/core/redis.py
import redis.asyncio as redis
from backend.core.config import settings

# Redis 커넥션 풀 설정
# health_check_interval: 30초마다 죽은 연결 감지 및 재연결 (10054 방지)
# socket_connect_timeout / socket_timeout: 대용량 청크 전송 시 타임아웃 방지
# retry_on_timeout: 일시적 타임아웃 시 자동 재시도
redis_pool = redis.ConnectionPool.from_url(
    settings.REDIS_URL,
    decode_responses=True,
    health_check_interval=30,
    socket_connect_timeout=10,
    socket_timeout=30,
    retry_on_timeout=True,
)

def get_redis_client():
    return redis.Redis(connection_pool=redis_pool)