"""
File    : backend/services/agents/electric/sub/law/interpreter.py
Author  : 김지우
Description : RAG로 검색된 KEC 법규 및 시방서를 파이썬이 연산할 수 있는 수치화된 Rule JSON으로 해석하는 LLM 에이전트
"""

import logging
from typing import List
from pydantic import BaseModel, Field
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_openai import ChatOpenAI

from backend.core.config import settings

logger = logging.getLogger(__name__)

# --- Pydantic을 이용한 강제 출력 스키마 정의 ---
class ExtractedRule(BaseModel):
    rule_id: str = Field(description="규정 식별자 (예: KEC-232, SPEC-01)")
    target_equipment_type: str = Field(description="적용 대상 설비명 (예: PANEL, BREAKER, CABLE)")
    rule_type: str = Field(description="규칙 유형 (DISTANCE, CAPACITY, HEIGHT 중 택일)")
    condition: str = Field(description="비교 조건 (MIN, MAX, EQUAL 중 택일)")
    threshold_value: float = Field(description="기준 수치 (예: 50.0)")
    unit: str = Field(description="단위 (예: mm, A, kW)")
    reference_text: str = Field(description="근거가 되는 원문 규정 내용")

class InterpretedRulesList(BaseModel):
    rules: List[ExtractedRule]

class InterpreterAgent:
    def __init__(self):
        use_sllm = getattr(settings, "USE_SLLM", False)
        self.llm = ChatOpenAI(
            model=settings.LLM_MODEL_NAME if use_sllm else "gpt-4o-mini",
            temperature=0,
            api_key=settings.LLM_API_KEY if use_sllm else settings.OPENAI_API_KEY,
            base_url=settings.LLM_ENDPOINT_URL if use_sllm else None,
        ).with_structured_output(InterpretedRulesList)

        self.system_prompt = """당신은 CAD-SLLM의 '법규 해석 서브 에이전트'입니다.
제공된 [시방서/KEC 원문]을 읽고, 파이썬 코드가 수치 비교 연산을 할 수 있도록 규정을 구조화된 JSON 데이터로 추출하십시오.
도면의 현재 상태를 계산하거나 판단하지 마십시오. 오직 '기준(Threshold)'만 추출합니다.

예시: "분전반과 벽면 사이는 최소 100mm 이격할 것"
-> target_equipment_type: "PANEL", rule_type: "DISTANCE", condition: "MIN", threshold_value: 100.0, unit: "mm"
"""

    async def analyze(self, spec_context: str) -> List[dict]:
        """검색된 문맥을 받아 수치 규칙(dict 리스트)으로 반환합니다."""
        if not spec_context or spec_context.strip() == "":
            return []

        user_prompt = f"[시방서/KEC 원문]\n{spec_context}\n\n위 규정에서 정량적인 수치 기준을 모두 추출하십시오."
        
        try:
            # 강제 구조화 출력 사용
            result: InterpretedRulesList = await self.llm.ainvoke([
                SystemMessage(content=self.system_prompt),
                HumanMessage(content=user_prompt)
            ])
            # Pydantic 모델을 dict 리스트로 변환하여 반환
            return [rule.model_dump() for rule in result.rules]
            
        except Exception as e:
            logger.error(f"[InterpreterAgent] 규정 해석 실패: {e}")
            return []