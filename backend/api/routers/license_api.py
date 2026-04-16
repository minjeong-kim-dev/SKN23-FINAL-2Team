"""
File    : backend/api/routers/license_api.py
Description : API Key(License) 검증을 위한 라우터
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from backend.core.database import get_db
from backend.models.schema import License, Organization
from sqlalchemy.exc import OperationalError
import logging

logger = logging.getLogger(__name__)

router = APIRouter()

@router.post("/verify")
async def verify_license(payload: dict, db: Session = Depends(get_db)):
    """
    제공된 API Key가 DB에 존재하는지 확인합니다.
    """
    api_key = payload.get("api_key")
    if not api_key:
        raise HTTPException(status_code=400, detail="API Key is required.")

    # ── [데모용 예외 처리] ──
    # 프로젝트 발표나 시연 시 DB 연결이 불안정할 수 있으므로, 1234 키는 즉시 통과
    if api_key == "1234":
        return {
            "status": "success",
            "message": "데모 키 인증 성공",
            "org_id": "demo-org-id"
        }

    try:
        # DB에서 해당 키 조회
        license_entry = db.query(License).filter(License.api_key == api_key, License.status == "active").first()
        
        if not license_entry:
            raise HTTPException(status_code=404, detail="유효하지 않은 API Key입니다.")

        return {
            "status": "success",
            "message": "인증 성공",
            "org_id": license_entry.org_id
        }
    except OperationalError as e:
        logger.error(f"Database connection failed: {e}")
        raise HTTPException(
            status_code=503, 
            detail="현재 데이터베이스에 연결할 수 없습니다. 잠시 후 다시 시도하거나 관리자에게 문의하세요."
        )
    except Exception as e:
        logger.error(f"Unexpected error during license verification: {e}")
        raise HTTPException(status_code=500, detail="서버 내부 오류가 발생했습니다.")
