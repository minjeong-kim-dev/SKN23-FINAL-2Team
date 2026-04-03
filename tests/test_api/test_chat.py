"""
File    : tests/test_api/test_chat.py
Author  : 양창일
WBS     : TEST-01, API-01
Create  : 2026-04-03
Description :
    POST /api/v1/chat 엔드포인트 단위 테스트.
    LLM 호출은 모킹하여 실제 API 비용 없이 구조 검증만 수행한다.

TODO(양창일):
    - LLM 응답 모킹 (pytest-mock)
    - 각 에이전트 타입별 라우팅 테스트
"""

import pytest
import uuid


@pytest.mark.asyncio
async def test_chat_requires_api_key(client):
    """X-API-Key 헤더 없으면 401 반환"""
    payload = {
        "session_id": str(uuid.uuid4()),
        "agent_type": "전기",
        "message": "접지선 규격을 확인해주세요",
    }
    response = await client.post("/api/v1/chat", json=payload)
    assert response.status_code == 401
