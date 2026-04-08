"""
File    : services/agents/architecture/architecture_agent.py
Author  : 김지우
Create  : 2026-04-07
Description : BaseAgent를 상속받아 구현된 건축 도메인 메인 에이전트

Modification History :
    - 2026-04-07 (김지우) : 건축 에이전트 틀
"""
from services.agents.base import BaseAgent 


class PipingAgent(BaseAgent):
    def __init__(self, api_key: str, base_url: str, db_conn):
        # 부모 클래스의 초기화 메서드 호출 (OpenAI 클라이언트 및 모델 설정)
        super().__init__(api_key, base_url)
        
        self.system_prompt = (
            "더미더미더미더미더미"
        )