"""
File    : backend/core/config.py
Author  : 김지우
Create  : 2026-04-07
Description : 환경변수 기반 애플리케이션 설정

Modification History :
    - 2026-04-07 (김지우) : .env 기반 DB 설정 및 연결 URL 조합 초기 구성
    - 2026-04-08 (김지우) : DATABASE_URL override 및 부가 설정 추가
    - 2026-04-08 (김민정) : vLLM 서버 및 SSH 터널 설정 추가
    - 2026-04-14 (양창일) : DB_HOST DB_PORT DB_NAME DB_USER 기반 연결을 우선 사용하도록 수정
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
        if self.DB_HOST and self.DB_PORT and self.DB_NAME and self.DB_USER:
            return (
                f"postgresql://{self.DB_USER}:{self.DB_PASSWORD}"
                f"@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
            )

        if self.database_url_override:
            return self.database_url_override

        raise ValueError("Database configuration is not set.")

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
