"""
File : backend/api/routes/auth.py
Author : 김다빈
Create : 2026-04-03
Description : API 키 검증 엔드포인트 (API-05)
              WEB 관련 엔드포인트는 web.py 별도 파일로 분리 예정 (김다빈 담당)

담당 : 김다빈 (API 키 검증), 양창일 (인프라)
"""

from fastapi import APIRouter, HTTPException, Header
from pydantic import BaseModel

router = APIRouter()


class KeyVerifyRequest(BaseModel):
    api_key: str


class KeyVerifyResponse(BaseModel):
    valid: bool
    plan: str | None = None   # Professional / Enterprise


@router.post("/verify-key", response_model=KeyVerifyResponse)
async def verify_api_key(body: KeyVerifyRequest):
    """
    C# 플러그인에서 최초 실행 시 API 키를 서버에 검증 요청한다 (CAD-04).
    TODO(김다빈): DB에서 실제 키 조회 및 플랜 반환
    """
    # 임시 stub — 실제 구현 시 DB 조회로 교체
    if not body.api_key.startswith("sk-"):
        raise HTTPException(status_code=401, detail="Invalid API key format")
    return KeyVerifyResponse(valid=True, plan="Professional")
