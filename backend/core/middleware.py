"""
File    : backend/core/middleware.py
Author  : 김다빈
WBS     : API-06
Create  : 2026-04-03
Description :
    모든 API 요청에서 X-API-Key 헤더를 추출하여 유효성을 검증하는 미들웨어.
    - 유효한 키: 요청 통과 + usage_logs 카운트 +1
    - 무효/만료 키: 401 Unauthorized 반환
    - 검증 제외 경로: /health, /docs, /openapi.json, /redoc

TODO(김다빈):
    - DB에서 api_keys 테이블 조회 (유효성, 플랜, 만료일 확인)
    - 요청마다 usage_logs 테이블에 호출 기록 INSERT
"""

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

SKIP_PATHS = {"/health", "/docs", "/openapi.json", "/redoc", "/api/v1/verify-key"}


class ApiKeyMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path in SKIP_PATHS:
            return await call_next(request)

        api_key = request.headers.get("X-API-Key")
        if not api_key:
            return JSONResponse(status_code=401, content={"detail": "X-API-Key 헤더가 없습니다."})

        # TODO(김다빈): DB 조회로 교체
        if not api_key.startswith("sk-"):
            return JSONResponse(status_code=401, content={"detail": "유효하지 않은 API 키입니다."})

        # TODO(김다빈): usage_logs 카운트 +1 비동기 기록
        request.state.api_key = api_key
        return await call_next(request)
