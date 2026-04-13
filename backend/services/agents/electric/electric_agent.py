"""
File    : backend/services/agents/electric/electric_agent.py
Author  : 양창일
Create  : 2026-04-07
Description : 전기 도메인 agent

Modification History :
    - 2026-04-06 (김지윤) : 초기 구조 생성
    - 2026-04-07 (김지윤) : 전기 agent 세부 로직 초안 작성
    - 2026-04-08 (양창일) : 공통 실행 인터페이스에 맞춰 정리
    - 2026-04-13 (양창일) : 도메인별 기본 검토 라벨 추가
    - 2026-04-13 (양창일) : 도메인별 review 설정 연동용 라벨 정리
"""

from backend.services.agents.base import BaseAgent


class ElectricAgent(BaseAgent):
    domain = "elec"
    review_label = "electrical review"
