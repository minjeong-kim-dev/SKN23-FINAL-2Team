"""
File    : backend/core/config.py
Author  : 김지우
Create  : 2026-04-07
Description : 환경변수 설정
Modification History :
    - 2026-04-07 (김지우) : .env의 개별 DB 설정값을 조합하여 접속 URL 생성
"""
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    # 1. .env에 있는 개별 변수들
    DB_HOST: str
    DB_PORT: int = 5432
    DB_NAME: str
    DB_USER: str
    DB_PASSWORD: str

    # 2. AWS/S3 설정
    AWS_ACCESS_KEY_ID: str
    AWS_SECRET_ACCESS_KEY: str
    AWS_S3_BUCKET_NAME: str
    AWS_REGION: str = "ap-northeast-2"

    # 3. 조립된 DATABASE_URL 
    @property
    def DATABASE_URL(self) -> str:
        return f"postgresql://{self.DB_USER}:{self.DB_PASSWORD}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()