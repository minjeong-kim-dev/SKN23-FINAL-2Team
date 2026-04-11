"""
File    : backend/core/database.py
Author  : 김지우
Create  : 2026-04-07
Description : SQLAlchemy 설정 및 DB 세션 생성기

Modification History :
    - 2026-04-07 (김지우) : DB 연결 및 개설
    - 2026-04-07 (김민정) : SSH 터널링 기능 추가 및 로컬 개발 환경 대응
"""
import os
from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from backend.core.config import settings

# --- SSH 터널링 초기화 (API-05 연동 및 로컬 개발 대응) ---
tunnel = None
db_url = settings.DATABASE_URL

# USE_SSH_TUNNEL=True
if settings.USE_SSH_TUNNEL:
    from sshtunnel import SSHTunnelForwarder
    
    # SSH 키 파일 존재 여부 확인
    if not os.path.exists(settings.SSH_KEY_PATH):
        print(f"⚠️ SSH 키 파일을 찾을 수 없습니다: {settings.SSH_KEY_PATH}")
    else:
        try:
            tunnel = SSHTunnelForwarder(
                (settings.SSH_HOST, settings.SSH_PORT),
                ssh_username=settings.SSH_USER,
                ssh_pkey=settings.SSH_KEY_PATH,
                remote_bind_address=(settings.DB_HOST, settings.DB_PORT),
                local_bind_address=('127.0.0.1', 0) # 가용한 포트 자동 할당
            )
            tunnel.start()
            
            # 터널을 통한 새로운 DB 접속 URL 생성
            db_url = (
                f"postgresql://{settings.DB_USER}:{settings.DB_PASSWORD}@"
                f"127.0.0.1:{tunnel.local_bind_port}/{settings.DB_NAME}"
            )
            print(f"✅ SSH 터널 활성화: 127.0.0.1:{tunnel.local_bind_port} -> {settings.DB_HOST}:{settings.DB_PORT}")
        except Exception as e:
            print(f"❌ SSH 터널 시작 실패: {e}")

# 1. AWS RDS(또는 로컬 SSH 터널)로 가는 엔진(통로) 생성
engine = create_engine(db_url)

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