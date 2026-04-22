"""
File    : backend/services/cad_service.py
Author  : 김지우
Create  : 2026-04-11
Description : CAD 데이터 처리 서비스

Modification History :
    - 2026-04-22 (김지우) : S3 매니저와 통합하여 CAD 데이터 처리 서비스 수정
"""

import logging
from backend.core.redis_client import get_redis_client
from backend.utils.s3_manager import S3Manager

logger = logging.getLogger(__name__)

class CadDataService:
    PATH_TTL = 259200  # 3일 (S3 경로 보관용)

    def __init__(self):
        self.redis = get_redis_client()
        self.s3_manager = S3Manager()

    async def cache_drawing_path(self, session_id: str, s3_path: str):
        """
        [OOM 방지 핵심]
        Redis에는 무거운 도면 데이터 대신 오직 S3 경로(포인터)만 가볍게 저장합니다.
        """
        if s3_path:
            await self.redis.setex(f"drawing_path:{session_id}", self.PATH_TTL, s3_path)

    async def save_to_s3(self, session_id: str, drawing_data: dict, org_id: str = "unknown", device_id: str = "unknown") -> str:
        """도면 원본을 S3에 업로드하고 URI를 반환합니다."""
        try:
            s3_key = self.s3_manager.get_s3_key(
                data_type="raw",
                org_id=org_id,
                device_id=device_id,
                uuid=session_id,
            )
            await self.s3_manager.upload_json_async(s3_key, drawing_data, use_kms=False)
            s3_uri = f"s3://{self.s3_manager.bucket_name}/{s3_key}"
            logger.info(f"[CadDataService] 도면 S3 저장 완료: {s3_uri}")
            return s3_uri
        except Exception as e:
            logger.error(f"[CadDataService] S3 저장 실패: {str(e)}")
            return ""

    async def process_and_cache(self, session_id: str, drawing_data: dict, org_id: str = "", device_id: str = "") -> bool:
        """S3에 저장 후, 그 경로만 Redis에 기록합니다."""
        s3_path = await self.save_to_s3(session_id, drawing_data, org_id, device_id)
        
        if not s3_path:
            logger.error(f"[CadDataService] S3 경로를 얻지 못해 Redis 기록을 취소합니다. Session: {session_id}")
            return False
            
        await self.cache_drawing_path(session_id, s3_path)
        return True

    async def get_drawing_data(self, session_id: str) -> dict:
        """Redis에서 경로를 찾아 S3에서 실제 데이터를 다운로드하여 반환합니다."""
        try:
            # 1. Redis에서 가벼운 S3 URI만 조회
            s3_uri = await self.redis.get(f"drawing_path:{session_id}")
            
            if s3_uri:
                s3_uri_str = s3_uri.decode() if isinstance(s3_uri, bytes) else s3_uri
                
                # 2. S3 URI에서 Key 파싱
                prefix = f"s3://{self.s3_manager.bucket_name}/"
                if s3_uri_str.startswith(prefix):
                    s3_key = s3_uri_str[len(prefix):]
                else:
                    s3_key = s3_uri_str
                
                # 3. S3에서 실제 도면 데이터 다운로드
                drawing_data = await self.s3_manager.download_json_async(s3_key)
                
                if drawing_data:
                    logger.info(f"[CadDataService] S3에서 도면 데이터 로드 성공: {s3_key}")
                    return drawing_data
                    
        except Exception as e:
            logger.error(f"[CadDataService] 데이터 조회 실패 (Session: {session_id}): {e}")

        logger.warning(f"[CadDataService] Session ID '{session_id}'에 해당하는 도면 데이터가 없습니다.")
        return {}

cad_service = CadDataService()