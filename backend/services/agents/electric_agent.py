"""
File    : backend/agents/electric_agent.py
Author  : 김지우
Create  : 2026-04-07
Description : 5개의 서브 에이전트를 관리하고 조율하는 메인 전기 에이전트 코어 클래스

Modification History :
    - 2026-04-06 (김지우) : 전기 에이전트 구조 설계
    - 2026-04-07 (김지우) : vLLM 연동 및 서브 에이전트 라우팅 로직 구현
"""

import json
import openai
from backend.agents.schemas import ELECTRIC_SUB_AGENT_TOOLS

class ElectricAgent:
    def __init__(self, api_key: str, base_url: str):
        self.client = openai.OpenAI(api_key=api_key, base_url=base_url)
        self.model = "qwen3.5-27b-qlora"
        self.system_prompt = (
            "당신은 CAD/VR 도면의 전력 계통을 검증하고 제어하는 수석 전기 에이전트입니다. "
            "매핑, 검색, 법률, 수정, 도면 에이전트를 적절히 호출하여 사용자의 요구사항을 해결하세요."
        )

    def process_request(self, user_query: str, current_layout: str):
        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": f"현재 도면 상태: {current_layout}\n사용자 요청: {user_query}"}
        ]

        # vLLM 서버 호출 및 Tool Calling 판단
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            tools=ELECTRIC_SUB_AGENT_TOOLS,
            tool_choice="auto"
        )

        response_message = response.choices[0].message
        
        if response_message.tool_calls:
            return self._dispatch_sub_agents(response_message.tool_calls)
        
        return response_message.content

    def _dispatch_sub_agents(self, tool_calls):
        # 호출된 서브 에이전트별 결과 수집
        execution_results = []
        for tool_call in tool_calls:
            func_name = tool_call.function.name
            args = json.loads(tool_call.function.arguments)
            
            # 각 에이전트별 처리 로직 라우팅
            result = self._route_to_sub_agent(func_name, args)
            execution_results.append({
                "agent": func_name,
                "output": result
            })
        
        return execution_results

    def _route_to_sub_agent(self, name: str, args: dict):
        # 실제 서브 에이전트 인스턴스 또는 함수와 연결
        if name == "call_mapping_agent":
            return {"status": "success", "data": "Topology updated"}
        elif name == "call_search_agent":
            return {"status": "success", "data": "Spec data retrieved from RDS"}
        elif name == "call_law_agent":
            return {"status": "success", "data": "Compliance check passed"}
        elif name == "call_modification_agent":
            return {"status": "success", "data": "New coordinates calculated"}
        elif name == "call_drawing_agent":
            return {"status": "success", "data": "Command sent to C# client"}
        
        return {"status": "error", "message": "Unknown agent routing"}