"""
File    : backend/services/agents/electric/sub/modification/planner.py
Author  : 김지우
Description : 위반 내역을 분석하여 물리적/논리적 수정 전략(Plan)을 수립하는 LLM 에이전트
"""

import logging
from typing import List, Dict, Any
from pydantic import BaseModel, Field
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_openai import ChatOpenAI
from backend.core.config import settings

logger = logging.getLogger(__name__)

class ModificationPlan(BaseModel):
    target_handle: str = Field(description="수정 대상 설비의 고유 ID(handle)")
    action_type: str = Field(description="수정 행위 (MOVE, RESIZE, CHANGE_SPEC, REMOVE 중 택일)")
    direction_hint: str = Field(description="이동 시 방향 지시 (LEFT, RIGHT, UP, DOWN, POSITIVE_X 등)")
    logic_reason: str = Field(description="이 전략을 선택한 논리적 근거")

class ModificationPlansList(BaseModel):
    plans: List[ModificationPlan]

class PlannerAgent:
    def __init__(self):
        use_sllm = getattr(settings, "USE_SLLM", False)
        self.llm = ChatOpenAI(
            model=settings.LLM_MODEL_NAME if use_sllm else "gpt-4o-mini",
            temperature=0,
            api_key=settings.LLM_API_KEY if use_sllm else settings.OPENAI_API_KEY,
        ).with_structured_output(ModificationPlansList)

        self.system_prompt = """당신은 전기 도면 수정 전략을 짜는 '설계 기획 에이전트'입니다.
법규 위반 리포트를 보고, 다른 설비와의 관계를 고려하여 가장 합리적인 수정 방향(Strategy)을 결정하십시오.
직접적인 좌표 계산은 하지 마십시오. 방향성과 행위의 종류만 결정합니다."""

    async def plan(self, violations: List[dict], mapped_entities: List[dict]) -> List[dict]:
        if not violations: return []

        user_prompt = f"""
        [위반 내역]
        {violations}
        
        [현재 도면 상태 요약]
        {mapped_entities[0].get('equipments') if mapped_entities else '데이터 없음'}
        
        위 위반 사항들을 해결하기 위한 최적의 수정 전략을 세워주세요.
        """
        
        try:
            result = await self.llm.ainvoke([
                SystemMessage(content=self.system_prompt),
                HumanMessage(content=user_prompt)
            ])
            return [p.model_dump() for p in result.plans]
        except Exception as e:
            logger.error(f"[PlannerAgent] 전략 수립 실패: {e}")
            return []