"""
File    : backend/core/database.py
Author  : 김지우
Create  : 2026-04-07
Description : SQLAlchemy 설정 및 DB 세션 생성기

Modification History :
    - 2026-04-07 (김지우) : DB 연결 및 개설
"""
from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from backend.core.config import settings

# 1. AWS RDS로 가는 엔진(통로) 생성
engine = create_engine(settings.DATABASE_URL)

# 2. 데이터를 주고받는 창구(Session) 설정
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# 3. DB 모델들의 부모 클래스
Base = declarative_base()

# 4. FastAPI에서 DB 세션을 안전하게 사용하기 위한 도구 (의존성 주입용)
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()