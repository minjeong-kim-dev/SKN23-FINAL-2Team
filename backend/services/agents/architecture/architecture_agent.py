"""
File    : backend/services/agents/architecture/architecture_agent.py
Author  : 양창일
Create  : 2026-04-07
Description : 건축 도메인 agent

Modification History :
    - 2026-04-07 (김지윤) : 초기 구조 생성
    - 2026-04-08 (양창일) : 클래스명 및 공통 실행 인터페이스 정리
    - 2026-04-13 (양창일) : 도메인별 기본 검토 라벨 추가
    - 2026-04-13 (양창일) : 도메인별 review 설정 연동용 라벨 정리
"""

from backend.services.agents.base import BaseAgent


class ArchitectureAgent(BaseAgent):
    domain = "arch"
    review_label = "architecture review"
