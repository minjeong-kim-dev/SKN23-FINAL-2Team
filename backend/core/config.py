"""
File    : backend/core/config.py
Author  : 김지우
Create  : 2026-04-07
Description : 환경변수 설정
Modification History :
    - 2026-04-07 (김지우) : .env의 개별 DB 설정값을 조합하여 접속 URL 생성
    - 2026-04-08 : DATABASE_URL 단일 변수 우선(Compose 등), S3 키는 업로드 시에만 필수
    - 2026-04-08 (김민정) : vLLM 서버 설정 추가, SSH 터널링(로컬 개발용) 설정 추가
"""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    database_url_override: str | None = Field(
        default=None,
        validation_alias="DATABASE_URL",
    )

    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DB_NAME: str = "postgres"
    DB_USER: str = "postgres"
    DB_PASSWORD: str = ""

    AWS_ACCESS_KEY_ID: str | None = None
    AWS_SECRET_ACCESS_KEY: str | None = None
    AWS_S3_BUCKET_NAME: str | None = None
    AWS_REGION: str = "ap-northeast-2"

    VLLM_SERVER_URL: str = "http://localhost:8000/v1"
    VLLM_API_KEY: str = "token-unused"
    VLLM_STATS_ENABLED: bool = True

    # LLM 서비스 설정 (llm_service.py 공통 인터페이스)
    LLM_ENDPOINT_URL: str = "http://localhost:8000"
    LLM_API_KEY: str = "token-unused"
    LLM_MODEL_NAME: str = "qwen3.5-27b-qlora"

    USE_SSH_TUNNEL: bool = False
    SSH_HOST: str = ""
    SSH_PORT: int = 22
    SSH_USER: str = ""
    SSH_KEY_PATH: str = ""

    @property
    def DATABASE_URL(self) -> str:
        if self.database_url_override:
            return self.database_url_override
        return (
            f"postgresql://{self.DB_USER}:{self.DB_PASSWORD}"
            f"@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
        )

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()