"""
File    : backend/core/config.py
Author  : 김지우
Create  : 2026-04-07
Description : 시스템 전반의 환경변수 및 고정 설정 관리
Modification History :
    - 2026-04-07 (김지우) : .env의 개별 DB 설정값을 조합하여 접속 URL 생성
    - 2026-04-08 (김지우) : S3 경로 규칙, 파일 제한 상수 및 AI 설정 추가
"""
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import computed_field, SecretStr
from typing import Set

class Settings(BaseSettings):
    
    DB_HOST: str
    DB_PORT: int = 5432
    DB_NAME: str
    DB_USER: str
    DB_PASSWORD: SecretStr

    @computed_field
    @property
    def DATABASE_URL(self) -> str:
        return f"postgresql://{self.DB_USER}:{self.DB_PASSWORD.get_secret_value()}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"

    AWS_ACCESS_KEY_ID: str
    AWS_SECRET_ACCESS_KEY: SecretStr
    AWS_S3_BUCKET_NAME: str
    AWS_REGION: str = "ap-northeast-2"
    
    S3_PREFIX_MASTER: str = "standards"
    S3_PREFIX_TEMP: str = "temp"

    ALLOWED_EXTENSIONS: Set[str] = {"pdf", "json", "txt", "docx"}
    MAX_FILE_SIZE: int = 50 * 1024 * 1024

    RUNPOD_API_KEY: SecretStr | None = None
    RUNPOD_ENDPOINT_ID: str | None = None
    OPENAI_API_KEY: SecretStr | None = None
    
    EMBEDDING_MODEL: str = "BGE-M3"
    CONTEXTUAL_RETRIEVAL_MODEL: str = "gpt-4o-mini" # 이거 바꿀거임 ㄱㄷ

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()