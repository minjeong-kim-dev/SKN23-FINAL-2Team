"""
File    : backend/services/agents/piping/sub/review/compliance.py
Author  : 송주엽
Date    : 2026-04-14
Description : 배관 시방서 기반 설비 배치 정합성 검증 에이전트 (RAG 문서 + LLM 추론)

Modification History :
    - 2026-04-09 (송주엽) : 설비 정합성 파싱 결과와 컴플라이언스 기준 연동 작성
    - 2026-04-14 (송주엽) : OpenAI 클라이언트 제거, llm_service.generate_answer() 사용
"""

import json

from backend.services.agents.piping.schemas import PipingViolationType
from backend.services import llm_service

_VIOLATION_TYPES_STR = " | ".join(v.value for v in PipingViolationType)

_SYSTEM_PROMPT = f"""당신은 CAD-SLLM Agent 파이프라인의 '배관설비 규정 검증 서브 에이전트'입니다.
오직 RAG를 통해 제공된 [시방서 규정]만을 근거로 [현재 도면 데이터]의 정합성을 평가하십시오.
사전 학습된 외부 지식을 개입시켜서는 안 됩니다.

[검증 지침]
1. 규정 수치 추출: 시방서에서 이격 거리, 허용 압력, 최소 기울기, 행거 간격, 구경 기준, 보온재 두께, 방화충전 요건, 내진 지지 기준 등을 파악합니다.
2. 상태 비교: 도면 데이터의 실제 수치와 기준값을 대조하여 위반 여부를 계산합니다.
3. 무결성 확인: 위반 사항이 없다면 반드시 빈 리스트 [] 만을 반환합니다.

[출력 JSON 스키마]
반드시 아래 구조의 JSON 객체만 반환하고, 부가 설명은 절대 포함하지 마십시오.
{{
  "violations": [
    {{
      "equipment_id": "문제 설비 ID (예: PMP-01, VLV-03)",
      "violation_type": "{_VIOLATION_TYPES_STR} 중 하나",
      "reference_rule": "위반 근거 시방서 원문",
      "current_value": "현재 도면 수치 (예: 0.6MPa, 3000mm)",
      "required_value": "규정 요구 수치 (예: 0.5MPa 이하, 2000mm 이하)",
      "reason": "논리적 위반 사유 요약"
    }}
  ]
}}"""


class ComplianceAgent:
    async def check_compliance(
        self, target_id: str, spec_context: str, layout_data: str
    ) -> list:
        user_prompt = f"""
[대상 설비 ID]: {target_id}
[시방서 규정]: {spec_context}
[현재 도면 데이터]: {layout_data}

위 데이터를 분석하여 JSON 스키마에 맞게 결과를 출력하십시오.
"""
        result = await llm_service.generate_answer(
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.0,
            response_format={"type": "json_object"},
        )

        if isinstance(result, dict):
            return result.get("violations", [])

        # 문자열로 반환된 경우 파싱 시도
        try:
            return json.loads(result).get("violations", [])
        except Exception:
            return []
