"""
File    : services/agents/sub/law.py
Author  : 김지우
Create  : 2026-04-07
Description : KEC 규정 기반 설비 배치 정합성 검증 에이전트 프롬프트 고도화

Modification History :
    - 2026-04-07 (김지우) : JSON 출력 스키마 및 제약 조건 강화
    - 2026-04-18 (김지우) : llm_service 연동 및 비동기 호출 구조로 리팩터링
"""

import json
import logging
# ✨ 수정: llm_service 모듈에서 generate_answer 함수를 직접 임포트합니다.
from backend.services.llm_service import generate_answer

logger = logging.getLogger(__name__)

class LawAgent:
    def __init__(self):
        self.system_prompt = """당신은 CAD-SLLM Agent 파이프라인의 '전기설비규정 검증 서브 에이전트'입니다.
오직 RAG를 통해 제공된 [시방서 규정]만을 근거로 [현재 도면 데이터]의 정합성을 평가하십시오. 사전 학습된 외부 지식을 개입시켜서는 안 됩니다.

[검증 지침]
1. 규정 수치 추출: 시방서에서 요구하는 이격 거리, 허용 전력, 설치 높이 등의 기준값을 파악합니다.
2. 상태 비교: 도면 데이터의 실제 수치와 기준값을 대조하여 위반 여부를 계산합니다.
3. 무결성 확인: 위반 사항이 없다면 반드시 빈 리스트 [] 만을 반환합니다.

[출력 JSON 스키마]
반드시 아래의 구조를 가진 JSON 객체만 반환해야 하며, 부가적인 인사말이나 설명은 절대 생략하십시오.
{
  "violations": [
    {
      "equipment_id": "문제가 발생한 설비의 ID (예: TR-01)",
      "violation_type": "위반 유형 (DISTANCE_ERROR, POWER_OVERLOAD, HEIGHT_ERROR 중 택일)",
      "reference_rule": "위반의 근거가 되는 시방서 원문",
      "current_value": "현재 도면의 수치 (예: 400mm)",
      "required_value": "규정상 요구되는 수치 (예: 600mm 이상)",
      "reason": "논리적인 위반 사유 요약"
    }
  ]
}"""

    async def check_compliance(self, target_id: str, spec_context: str, layout_data: str):
        user_prompt = f"""
        [대상 설비 ID]: {target_id}
        [시방서 규정]: {spec_context}
        [현재 도면 데이터]: {layout_data}
        
        위 데이터를 분석하여 JSON 스키마에 맞게 결과를 출력하십시오.
        """

        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": user_prompt}
        ]

        try:
            # ✨ 수정: 직접 임포트한 generate_answer 사용
            response_data = await generate_answer(
                messages=messages,
                response_format={"type": "json_object"}
            )
            return response_data.get("violations", [])
            
        except Exception as e:
            logger.error(f"[LawAgent] LLM 통신 오류: {str(e)}")
            return []