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
from backend.services.storage_service import cleanup_expired_s3_objects

scheduler = AsyncIOScheduler()

def setup_scheduler():
    # 1시간마다 실행되도록 등록
    scheduler.add_job(
        cleanup_expired_s3_objects,
        IntervalTrigger(hours=1),
        id="cleanup_temp_specs",
        replace_existing=True
    )
    return scheduler