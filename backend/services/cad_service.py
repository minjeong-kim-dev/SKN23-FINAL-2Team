import json
import logging
import asyncio
from backend.core.redis_client import get_redis_client

# ✨ 공용 S3Manager 임포트 (경로 통일 및 암호화 지원)
from backend.utils.s3_manager import S3Manager

logger = logging.getLogger(__name__)

class CadDataService:
    # Redis TTL: 30분 핫캐시 (분석 중 반복 조회용)
    HOT_TTL   = 1800   # 30분
    # S3 경로 포인터는 3일 유지 (storage_service TTL과 맞춤)
    PATH_TTL  = 259200 # 3일

    def __init__(self):
        self.redis = get_redis_client()
        # ✨ 중복된 boto3 초기화 코드를 지우고 S3Manager로 통일
        self.s3_manager = S3Manager()

    # ── 수신 즉시: 전체 JSON을 핫캐시 + S3 경로 포인터 저장 ──────────
    async def cache_drawing(
        self,
        session_id: str,
        drawing_data: dict,
        s3_path: str = "",
    ):
        """
        Redis에 두 종류의 키를 저장합니다:
          drawing:{session_id}      → 전체 JSON  (HOT_TTL: 30분 핫캐시)
          drawing_path:{session_id} → S3 경로    (PATH_TTL: 3일)
        """
        pipe = self.redis.pipeline()
        pipe.setex(f"drawing:{session_id}", self.HOT_TTL, json.dumps(drawing_data, ensure_ascii=False))
        if s3_path:
            pipe.setex(f"drawing_path:{session_id}", self.PATH_TTL, s3_path)
        await pipe.execute()

    # ── 백그라운드: S3 저장 후 경로 획득 ─────────────
    async def save_to_s3(self, session_id: str, drawing_data: dict, org_id: str = "unknown", device_id: str = "unknown") -> str:
        """
        S3에 도면 원본 데이터를 저장하고 S3 URI를 반환합니다.
        """
        try:
            # 1. S3Manager의 경로 생성 규칙 사용
            s3_key = self.s3_manager.get_s3_key(
                data_type='raw',
                org_id=org_id,
                device_id=device_id,
                uuid=session_id
            )

            # 2. 비동기 업로드 실행
            await self.s3_manager.upload_json_async(s3_key, drawing_data, use_kms=False)
            
            s3_uri = f"s3://{self.s3_manager.bucket_name}/{s3_key}"
            logger.info(f"[CadDataService] 도면 원본 저장 완료: {s3_uri}")
            
            return s3_uri
        except Exception as e:
            logger.error(f"[CadDataService] S3 저장 실패: {str(e)}")
            return ""

    async def process_and_cache(self, session_id: str, drawing_data: dict, org_id: str = "", device_id: str = ""):
        """
        핫캐시 + OOM 방지 (Claim Check 패턴) 통합
        """
        # 1. S3에 먼저 저장하고 경로 획득
        s3_path = await self.save_to_s3(session_id, drawing_data, org_id, device_id)
        
        # 2. Redis 핫캐시(30분) 및 S3 경로(3일) 동시 저장
        # s3_uri 대신 s3_path 전달
        await self.cache_drawing(session_id, drawing_data, s3_path=s3_path)
        return True

    # ── 도면 데이터 조회: 핫캐시 → S3 폴백 → 재캐싱 ─────────────────
    async def get_drawing_data(self, session_id: str) -> dict:
        """
        1차: Redis 핫캐시 (drawing:{session_id})
        2차: S3 폴백     (drawing_path:{session_id} → S3 다운로드 → 재캐싱)
        둘 다 없으면: {} 반환
        """
        # 1차: 핫캐시 (가장 빠름)
        try:
            cached = await self.redis.get(f"drawing:{session_id}")
            if cached:
                return json.loads(cached)
        except Exception as e:
            logger.warning(f"[Redis] 핫캐시 조회 실패: {e}")

        # 2차: S3 폴백 (OOM으로 핫캐시가 날아갔거나 30분이 지난 경우)
        try:
            s3_uri = await self.redis.get(f"drawing_path:{session_id}")
            if s3_uri:
                s3_uri_str = s3_uri.decode() if isinstance(s3_uri, bytes) else s3_uri
                s3_key = s3_uri_str.replace(f"s3://{self.s3_manager.bucket_name}/", "")
                
                # S3Manager를 통해 다운로드
                drawing_data = await self.s3_manager.download_json_async(s3_key)
                
                if drawing_data:
                    logger.info(f"[S3] 핫캐시 miss → S3 복구 성공: {s3_key}")
                    # 재캐싱 (30분 핫캐시 복원)
                    await self.cache_drawing(session_id, drawing_data, s3_uri_str)
                    return drawing_data
        except Exception as e:
            logger.warning(f"[S3] 폴백 조회 실패: {e}")

        logger.warning(f"[CadService] session_id={session_id} 도면 데이터 없음")
        return {}

cad_service = CadDataService()