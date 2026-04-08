"""
File    : services/agents/electric/electric_agent.py
Author  : 김지우
Create  : 2026-04-07
Description : BaseAgent를 상속받아 구현된 전기 도메인 메인 에이전트

Modification History :
    - 2026-04-06 (김지우) : 전기 에이전트 구조 설계
    - 2026-04-07 (김지우) : vLLM 연동 및 서브 에이전트 라우팅 로직 구현
    - 2026-04-07 (김지우) : 도메인 분리, BaseAgent 상속 및 WorkflowHandler 연동
"""

from services.agents.base import BaseAgent
from services.agents.electric.schemas import ELECTRIC_SUB_AGENT_TOOLS
from services.agents.electric.workflow_handler import ElectricWorkflowHandler

class ElectricAgent(BaseAgent):
    def __init__(self, api_key: str, base_url: str, db_conn):
        # 부모 클래스의 초기화 메서드 호출 (OpenAI 클라이언트 및 모델 설정)
        super().__init__(api_key, base_url)
        
        self.system_prompt = (
            "당신은 CAD/VR 도면의 전력 계통을 검증하고 제어하는 수석 전기 에이전트입니다. "
            "매핑, 검색, 법률, 수정, 도면 에이전트를 적절히 호출하여 사용자의 요구사항을 해결하세요."
        )
        
        # 툴 호출 처리를 전담하는 워크플로우 핸들러 연결
        self.workflow_handler = ElectricWorkflowHandler(db_conn)

    def process_request(self, user_query: str, current_layout: str):
        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": f"현재 도면 상태: {current_layout}\n사용자 요청: {user_query}"}
        ]

        # BaseAgent에 구현된 API 호출 로직 재사용
        response = self.generate_response(messages, tools=ELECTRIC_SUB_AGENT_TOOLS)
        response_message = response.choices[0].message
        
        # LLM이 툴 호출을 지시한 경우 핸들러로 전달하여 서브 에이전트 파이프라인 실행
        if response_message.tool_calls:
            return self.workflow_handler.handle_tool_calls(response_message.tool_calls)
        
        # 일반적인 텍스트 응답인 경우
        return response_message.content