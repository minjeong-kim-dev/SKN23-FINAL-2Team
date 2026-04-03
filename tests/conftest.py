"""
File    : tests/conftest.py
Author  : 전원
WBS     : TEST-01
Create  : 2026-04-03
Description :
    pytest 공통 픽스처 정의.
    - 테스트용 FastAPI 클라이언트
    - 인메모리 SQLite DB (테스트 격리)
    - 샘플 CAD JSON 픽스처

TODO(전원):
    - DB 픽스처: 테스트마다 테이블 초기화
    - LLM 모킹: 실제 API 호출 없이 응답 고정
"""

import pytest
from httpx import AsyncClient, ASGITransport
from backend.app import app


@pytest.fixture
async def client():
    """테스트용 비동기 HTTP 클라이언트"""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
def sample_cad_json() -> dict:
    """테스트용 샘플 CAD JSON (EXT-02 형식)"""
    return {
        "layers": ["0", "전기", "배관"],
        "entities": [
            {"type": "LINE", "layer": "전기", "start": [0, 0], "end": [100, 0]},
            {"type": "BLOCK", "layer": "전기", "name": "CB-100A",
             "attributes": [{"tag": "RATING", "value": "100A"}]},
            {"type": "DIMENSION", "layer": "전기", "measurement": 2.5},
        ],
    }
