"""
File    : backend/agents/base.py
Author  : 김지우
Create  : 2026-04-07
Description : 모든 에이전트 클래스의 기반이 되는 베이스 클래스 정의

Modification History :
    - 2026-04-07 (김지우) : 초기 인터페이스 설계
"""

import openai

class BaseAgent:
    def __init__(self, api_key: str, base_url: str):
        self.client = openai.OpenAI(api_key=api_key, base_url=base_url)
        self.model = "qwen3.5-27b-qlora"

    def generate_response(self, messages, tools=None):
        return self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            tools=tools,
            tool_choice="auto" if tools else None
        )