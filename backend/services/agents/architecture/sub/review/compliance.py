"""
File    : backend/services/agents/architecture/sub/review/compliance.py
Author  : 김다빈
WBS     : AI-05 (건축 도메인 에이전트)
Create  : 2026-04-15

Description :
    건축법 시행령 기준 도면 정합성 검증 에이전트 (RAG 문서 + LLM 추론).
    ParserAgent가 반환한 ArchDrawingContext + RAG 검색된 법규 원문을 기반으로
    위반 항목을 추출합니다.

    ComplianceAgent는 오직 제공된 [건축법 규정]만을 근거로 판단하며,
    사전 학습 지식을 단독으로 사용해서는 안 됩니다.
"""

import json

from backend.services.agents.architecture.schemas import ArchViolationType
from backend.services import llm_service

_VIOLATION_TYPES_STR = " | ".join(v.value for v in ArchViolationType)

_SYSTEM_PROMPT = f"""당신은 CAD-SLLM Agent 파이프라인의 '건축법 규정 검증 서브 에이전트'입니다.
오직 RAG를 통해 제공된 [건축법 규정]만을 근거로 [도면 데이터]의 정합성을 평가하십시오.
사전 학습된 외부 지식을 단독으로 개입시켜서는 안 됩니다.

[검증 지침]
1. 규정 수치 추출: 방화구획 면적, 복도·통로 최소 폭, 피난 거리, 계단 폭·단높이·단너비,
   층고 최솟값, 채광·환기창 면적 비율, 방화문 규격, 벽체 두께, 최소 실 면적 등을 파악합니다.
2. 상태 비교: 도면 수치(mm² / mm)와 기준값을 직접 대조하여 위반 여부를 판단합니다.
3. handle 식별: 위반 엔티티의 handle 값(CAD 고유 ID)을 반드시 포함합니다.
4. 무결성 확인: 위반 사항이 없다면 violations를 빈 배열로 반환합니다.

[출력 JSON 스키마]
반드시 아래 구조의 JSON 객체만 반환하고, 부가 설명은 절대 포함하지 마십시오.
{{
  "violations": [
    {{
      "handle": "위반 엔티티 handle (CAD JSON의 handle 값 그대로)",
      "entity_type": "DIMENSION | HATCH | INSERT | LWPOLYLINE 등",
      "layer": "레이어 이름",
      "violation_type": "{_VIOLATION_TYPES_STR} 중 하나",
      "reference_rule": "위반 근거 법규 원문 (조항명 포함)",
      "current_value": "현재 도면 수치 (예: 800mm, 1200mm²)",
      "required_value": "규정 요구 수치 (예: 1200mm 이상, 3000mm² 이하)",
      "severity": "Critical | Major | Minor",
      "reason": "논리적 위반 사유 요약"
    }}
  ]
}}"""


class ComplianceAgent:
    async def check_compliance(
        self,
        drawing_context: dict,
        spec_context: str,
        focus_area: str = "",
    ) -> list:
        """
        Parameters
        ----------
        drawing_context : ArchParserAgent.parse() 반환값
        spec_context    : QueryAgent가 검색한 건축법 규정 원문
        focus_area      : 검토 집중 영역 힌트 (빈 문자열 = 전체)
        """
        focus_hint = f"\n[검토 집중 영역]: {focus_area}" if focus_area else ""
        ctx_json = json.dumps(drawing_context, ensure_ascii=False)

        user_prompt = f"""
[건축법 규정]:
{spec_context}

[도면 데이터 요약]:
{ctx_json}
{focus_hint}

위 데이터를 분석하여 JSON 스키마에 맞게 위반 결과를 출력하십시오.
위반이 없으면 violations를 빈 배열로 반환하십시오.
"""
        result = await llm_service.generate_answer(
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user",   "content": user_prompt},
            ],
            temperature=0.0,
            response_format={"type": "json_object"},
        )

        if isinstance(result, dict):
            return result.get("violations", [])

        try:
            return json.loads(result).get("violations", [])
        except Exception:
            return []
