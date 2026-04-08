"""
File    : backend/services/agents/base.py
Author  : 양창일
Create  : 2026-04-07
Description : 각 도메인 agent가 공통으로 상속받는 기본 클래스

Modification History :
    - 2026-04-07 (김지윤) : 초기 구조 생성
    - 2026-04-08 (양창일) : 도메인 공통 stub 실행 로직 정리
"""

from typing import Any


class BaseAgent:
    domain: str = "unknown"

    async def run(self, payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "received_payload": payload,
        }
