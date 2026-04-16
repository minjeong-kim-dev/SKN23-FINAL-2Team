"""
File    : backend/workers/scheduler.py
Author  : 김지우
Create  : 2026-04-13
Description : 트리거 관리

Modification History :
    - 2026-04-13 (김지우) : 트리거 관리
"""
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.cron import CronTrigger
from backend.services.storage_service import cleanup_expired_s3_objects
import logging
from sqlalchemy import text
from backend.core.database import SessionLocal

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler()

def reset_daily_tokens():
    """매일 자정(00:00)에 모든 고객사의 잔여 토큰 한도를 초기화"""
    try:
        with SessionLocal() as db:
            # daily_token_limit가 세팅되어 있는(결제한) 회사를 대상으로 잔여량을 원본 값으로 엎어치기
            db.execute(text("UPDATE organizations SET remaining_daily_tokens = daily_token_limit WHERE daily_token_limit IS NOT NULL"))
            db.commit()
            logger.info("자정 스케줄러: 모든 기업의 일일 토큰 한도가 리셋되었습니다.")
    except Exception as e:
        logger.error(f"자정 스케줄러 토큰 리셋 실패: {e}")


def setup_scheduler():
    # 기존: S3 임시 파일 1시간 주기 삭제
    scheduler.add_job(
        cleanup_expired_s3_objects,
        IntervalTrigger(hours=1),
        id="cleanup_temp_specs",
        replace_existing=True
    )
    
    # 신규: 매일 자정 정각(00:00, 한국시간 기준)에 토큰 리셋
    scheduler.add_job(
        reset_daily_tokens,
        CronTrigger(hour=0, minute=0, timezone="Asia/Seoul"),
        id="reset_daily_tokens_at_midnight",
        replace_existing=True
    )
    
    return scheduler