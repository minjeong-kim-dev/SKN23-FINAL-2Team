"""
File    : backend/services/agents/piping/piping_agent.py
Author  : 양창일
Create  : 2026-04-07
Description : 배관 도메인 agent

Modification History :
    - 2026-04-07 (김지우) : 초기 구조 생성
    - 2026-04-08 (양창일) : 클래스명 및 공통 실행 인터페이스 정리
    - 2026-04-08 (송주엽) : 배관 도메인 agent 세부 로직 초안 작성
"""

import json
import logging
from typing import Dict, Any

from backend.services.agents.base import BaseAgent
from backend.services.agents.piping.workflow_handler import PipingWorkflowHandler
from backend.services.agents.piping.sub.mapping import MappingAgent

# 1. 라우팅 전용 가벼운 프롬프트 
CLASSIFIER_PROMPT = """당신은 배관 도면 검토 전문 AI 에이전트의 '의도 분류 라우터'입니다.
사용자의 요청을 분석하여 다음 3가지 중 하나로 분류하세요.

[분류 기준]
- "query": 법령/기준/도면 정보를 묻는 단순 질문
- "review": 도면 검토/분석 및 위반 사항 탐색 요청
- "action": 도면 직접 수정 지시 또는 마크업 추가

반드시 'classify_intent' 도구를 호출하여 결과를 JSON 형태로 반환해야 합니다."""

# 2. 실제 검토/답변용 무거운 프롬프트 (나중에 고도화)
PIPING_EXPERT_PROMPT = """당신은 20년 경력의 기계설비/배관 전문 엔지니어입니다... (중략)"""

class PipingAgent(BaseAgent):
    def __init__(self, session, config):
        # BaseAgent에는 실제 답변용 프롬프트를 넘겨줍니다.
        super().__init__(
            system_prompt=PIPING_EXPERT_PROMPT, 
            model=config.llm_model,
        )
        self.session = session
        self.config = config
        self.workflow = PipingWorkflowHandler(session, config)
        self.mapping_agent = MappingAgent(session, config)

    async def handle_message(self, message: str, context: Dict[str, Any] = None):
        """사용자 메시지 처리 진입점"""
        if context is None:
            context = {}

        # 1. 도면 최초 로드 시 맵핑 (상태를 context 기준으로 판단)
        if context.get("drawing_loaded") and not context.get("is_mapped", False):
            logging.info("[PipingAgent] 도면 데이터 맵핑 시작...")
            mapping_result = await self.mapping_agent.run(context)
            context["mapping_table"] = mapping_result
            context["is_mapped"] = True 

        # 2. LLM으로 의도 분류 (3분류)
        intent = await self._classify_intent(message)
        logging.info(f"[PipingAgent] 사용자 의도 분류 완료: {intent}")

        # 3. 분류 결과에 따라 워크플로우로 라우팅
        return await self.workflow.route(intent, message, context)

    async def _classify_intent(self, message: str) -> str:
        """LLM에게 query/review/action 3분류 요청 (Tool Calling 사용)"""
        
        tools = [{
            "type": "function",
            "function": {
                "name": "classify_intent",
                "description": "사용자 메시지의 의도를 분류합니다",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "intent": {
                            "type": "string",
                            "enum": ["query", "review", "action"],
                        },
                        "reason": {"type": "string", "description": "분류 근거를 짧게 작성하세요"}
                    },
                    "required": ["intent", "reason"]
                }
            }
        }]

        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": CLASSIFIER_PROMPT},
                    # 🔥 작성하신 예시를 대화(Few-Shot) 형태로 주입하여 정확도 극대화
                    {"role": "user", "content": "소방 배관의 최소 구경 규정이 어떻게 돼?"},
                    {"role": "assistant", "content": '{"intent": "query", "reason": "규정 단순 질문"}'},
                    
                    {"role": "user", "content": "현재 1층 도면에 배관 사이즈 위반 사항 있는지 싹 다 찾아줘"},
                    {"role": "assistant", "content": '{"intent": "review", "reason": "전체 검토 요청"}'},
                    
                    {"role": "user", "content": "방금 찾은 위반 사항 중에서 100A짜리는 전부 150A로 변경해"},
                    {"role": "assistant", "content": '{"intent": "action", "reason": "도면 수정 지시"}'},
                    
                    # 실제 사용자 메시지
                    {"role": "user", "content": message}
                ],
                tools=tools,
                tool_choice={"type": "function", "function": {"name": "classify_intent"}},
                temperature=0.0 # 분류는 무조건 0 (일관성 유지)
            )
            
            tool_call = response.choices[0].message.tool_calls[0]
            args = json.loads(tool_call.function.arguments)
            return args.get("intent", "query") 

        except Exception as e:
            logging.error(f"[의도 분류 실패] 기본값 'query'로 폴백합니다. 에러: {e}")
            return "query" # 시스템이 뻗지 않도록 안전망 구축
