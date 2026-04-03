"""
File    : tests/test_api/test_health.py
Author  : 김민정
WBS     : TEST-01, API-05
Create  : 2026-04-03
Description :
    GET /api/v1/health 엔드포인트 단위 테스트.

TODO(김민정): 실제 health 응답 필드 검증 추가
"""

import pytest


@pytest.mark.asyncio
async def test_health_returns_200(client):
    response = await client.get("/health")
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_health_has_status_field(client):
    response = await client.get("/health")
    assert "status" in response.json()
