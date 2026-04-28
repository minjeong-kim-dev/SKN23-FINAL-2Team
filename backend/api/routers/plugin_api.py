"""
File    : backend/api/routers/plugin_api.py
Author  : AutoGen
Create  : 2026-04-28
Description : 플러그인 버전 체크 및 바이너리 스트리밍 다운로드 API

    백엔드(EC2)가 S3에서 플러그인 zip을 읽어 클라이언트에게 바이트 스트림으로
    직접 전송하는 방식. 클라이언트는 S3에 직접 접근하지 않으므로 버킷을
    완전히 비공개(Private)로 유지 가능.

Endpoints:
    GET  /api/v1/plugin/version-check  — 최신 버전 정보 조회
    GET  /api/v1/plugin/download       — 플러그인 zip 바이너리 스트리밍
"""

import logging
from fastapi import APIRouter, HTTPException, Header
from fastapi.responses import StreamingResponse
from sqlalchemy import text

from backend.utils.s3_manager import S3Manager

logger = logging.getLogger(__name__)

router = APIRouter()

# ── S3 키 규칙 ──────────────────────────────────────────────────────────
PLUGIN_META_KEY = "plugin/latest.json"  # {"latest_version":"1.0.0","zip_key":"plugin/CadSllmAgent_v1.0.0.zip","release_notes":"...","file_size":123456}
STREAM_CHUNK_SIZE = 1024 * 256  # 256 KB per chunk


def _get_s3() -> S3Manager:
    return S3Manager()


async def _verify_api_key(api_key: str) -> bool:
    """API 키가 유효한지 간단 검증 (DB 조회 없이 환경에서 허용된 키 목록 또는 licenses 테이블 참조).
    현재는 빈 키만 거부. 프로덕션에서는 DB 조회로 강화."""
    if not api_key or not api_key.strip():
        return False
    return True


# ── 1. 버전 체크 ─────────────────────────────────────────────────────────
@router.get("/version-check")
async def version_check(x_api_key: str = Header(default="")):
    """S3의 plugin/latest.json을 읽어 최신 버전 정보를 반환한다.

    Response:
        {
            "latest_version": "1.0.0",
            "release_notes": "초기 배포",
            "file_size": 12345678
        }
    """
    if not await _verify_api_key(x_api_key):
        raise HTTPException(status_code=401, detail="유효하지 않은 API Key입니다.")

    try:
        s3 = _get_s3()
        meta = await s3.download_json_async(PLUGIN_META_KEY)
        return {
            "latest_version": meta.get("latest_version", "0.0.0"),
            "release_notes": meta.get("release_notes", ""),
            "file_size": meta.get("file_size", 0),
        }
    except Exception as e:
        logger.error(f"[Plugin] version-check 실패: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"버전 정보 조회 실패: {str(e)}"
        )


# ── 2. 바이너리 스트리밍 다운로드 ──────────────────────────────────────
@router.get("/download")
async def download_plugin(x_api_key: str = Header(default="")):
    """S3에서 최신 플러그인 zip을 읽어 HTTP 응답 본문에 바이트 스트림으로 전송.

    클라이언트는 이 엔드포인트에 GET 요청 → 응답 Body를 파일로 저장하면 됨.
    S3 접근은 백엔드만 수행하므로 버킷 비공개 유지 가능.
    """
    if not await _verify_api_key(x_api_key):
        raise HTTPException(status_code=401, detail="유효하지 않은 API Key입니다.")

    try:
        s3 = _get_s3()

        # 1) latest.json 에서 zip 키 가져오기
        meta = await s3.download_json_async(PLUGIN_META_KEY)
        zip_key = meta.get("zip_key")
        if not zip_key:
            raise HTTPException(status_code=404, detail="배포된 플러그인이 없습니다.")

        version = meta.get("latest_version", "unknown")
        file_size = meta.get("file_size", 0)

        # 2) S3에서 오브젝트를 직접 스트리밍
        s3_obj = s3.s3_client.get_object(
            Bucket=s3.bucket_name,
            Key=zip_key,
        )
        body = s3_obj["Body"]
        content_length = s3_obj.get("ContentLength", file_size)

        def _stream_generator():
            """S3 Body를 청크 단위로 읽어 yield"""
            try:
                while True:
                    chunk = body.read(STREAM_CHUNK_SIZE)
                    if not chunk:
                        break
                    yield chunk
            finally:
                body.close()

        filename = f"CadSllmAgent_v{version}.zip"
        headers = {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Plugin-Version": version,
        }
        if content_length:
            headers["Content-Length"] = str(content_length)

        logger.info(f"[Plugin] download 시작: {zip_key} ({content_length} bytes)")

        return StreamingResponse(
            _stream_generator(),
            media_type="application/zip",
            headers=headers,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[Plugin] download 실패: {e}")
        raise HTTPException(
            status_code=500,
            detail=f"플러그인 다운로드 실패: {str(e)}"
        )
