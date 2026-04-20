import json
import asyncio
import logging
import boto3
from botocore.exceptions import ClientError
from backend.core.config import settings
from backend.core.redis_client import get_redis_client


class CadDataService:
    # Redis TTL: 30분 핫캐시 (분석 중 반복 조회용)
    # → 만료 후엔 S3에서 복구하므로 OOM 위험 없음
    HOT_TTL   = 1800   # 30분
    # S3 경로 포인터는 3일 유지 (storage_service TTL과 맞춤)
    PATH_TTL  = 259200 # 3일

    def __init__(self):
        self.redis  = get_redis_client()
        self.bucket = settings.AWS_S3_BUCKET_NAME
        self.s3 = boto3.client(
            "s3",
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            region_name=settings.AWS_REGION,
        )

    # ── 수신 즉시: 전체 JSON을 핫캐시 + S3 경로 포인터 저장 ──────────
    async def cache_drawing(
        self,
        session_id: str,
        drawing_data: dict,
        s3_path: str = "",
    ):
        """
        Redis에 두 종류의 키를 저장합니다:
          drawing:{session_id}       → 전체 JSON  (HOT_TTL: 30분 핫캐시)
          drawing_path:{session_id}  → S3 경로    (PATH_TTL: 3일)

        S3 경로를 미리 알고 있으면 같이 저장해 두면 나중에 S3 폴백에 사용됩니다.
        백그라운드 S3 저장이 완료되기 전이라도 핫캐시 덕분에 분석은 즉시 가능합니다.
        """
        pipe = self.redis.pipeline()
        pipe.setex(f"drawing:{session_id}",      self.HOT_TTL,  json.dumps(drawing_data))
        if s3_path:
            pipe.setex(f"drawing_path:{session_id}", self.PATH_TTL, s3_path)
        await pipe.execute()

    # ── 백그라운드: S3 저장 후 경로 포인터를 Redis에 기록 ─────────────
    def save_to_s3(
        self,
        session_id: str,
        drawing_data: dict,
        org_id: str = "",
        device_id: str = "",
    ):
        """S3에 도면 원본을 저장하고 경로를 반환합니다.

        경로: {org_id}/{device_id}/cad/raw/{session_id}.json
        org_id / device_id 가 없으면 legacy 경로(raw/{session_id}.json)로 폴백.
        저장 완료 후 Redis 경로 포인터를 동기로 업데이트합니다.
        """
        try:
            s3_path = (
                f"{org_id}/{device_id}/cad/raw/{session_id}.json"
                if org_id and device_id
                else f"raw/{session_id}.json"
            )
            self.s3.put_object(
                Bucket=self.bucket,
                Key=s3_path,
                Body=json.dumps(drawing_data, ensure_ascii=False),
                ContentType="application/json",
                ServerSideEncryption="AES256",
            )
            logging.info("[S3] 도면 원본 저장 완료: %s", s3_path)

            # S3 저장 완료 후 경로 포인터를 Redis에 동기 기록
            # (이후 핫캐시 만료 시 S3 폴백에 사용됨)
            try:
                import redis as _redis_sync
                r = _redis_sync.from_url(
                    f"redis://{settings.REDIS_HOST}:{settings.REDIS_PORT}/{settings.REDIS_DB}"
                )
                r.setex(f"drawing_path:{session_id}", self.PATH_TTL, s3_path)
            except Exception:
                pass  # 포인터 저장 실패해도 S3 원본은 안전

            return s3_path
        except Exception as e:
            logging.error("[S3] 저장 실패: %s", e)
            return ""

    # ── 도면 데이터 조회: 핫캐시 → S3 폴백 → 재캐싱 ─────────────────
    async def get_drawing_data(self, session_id: str) -> dict:
        """
        1차: Redis 핫캐시 (drawing:{session_id})
        2차: S3 폴백     (drawing_path:{session_id} → S3 다운로드 → 재캐싱)
        둘 다 없으면: {} 반환
        """
        # 1차: 핫캐시
        try:
            cached = await self.redis.get(f"drawing:{session_id}")
            if cached:
                return json.loads(cached)
        except Exception as e:
            logging.warning("[Redis] 핫캐시 조회 실패: %s", e)

        # 2차: S3 폴백
        try:
            s3_path = await self.redis.get(f"drawing_path:{session_id}")
            if s3_path:
                s3_key = s3_path.decode() if isinstance(s3_path, bytes) else s3_path
                drawing_data = await asyncio.to_thread(self._download_from_s3, s3_key)
                if drawing_data:
                    logging.info("[S3] 핫캐시 miss → S3 복구 성공: %s", s3_key)
                    # 재캐싱 (30분 핫캐시 복원)
                    await self.redis.setex(
                        f"drawing:{session_id}", self.HOT_TTL,
                        json.dumps(drawing_data)
                    )
                    return drawing_data
        except Exception as e:
            logging.warning("[S3] 폴백 조회 실패: %s", e)

        logging.warning("[CadService] session_id=%s 도면 데이터 없음", session_id)
        return {}

    def _download_from_s3(self, s3_key: str) -> dict:
        try:
            obj = self.s3.get_object(Bucket=self.bucket, Key=s3_key)
            return json.loads(obj["Body"].read().decode("utf-8"))
        except ClientError as e:
            logging.error("[S3] 다운로드 실패 (%s): %s", s3_key, e)
            return {}

    async def process_and_cache(
        self,
        session_id: str,
        drawing_data: dict,
        org_id: str = "",
        device_id: str = "",
    ):
        """하위 호환용 — Redis + S3 순차 처리."""
        await self.cache_drawing(session_id, drawing_data)
        self.save_to_s3(session_id, drawing_data, org_id, device_id)
        return True


cad_service = CadDataService()
