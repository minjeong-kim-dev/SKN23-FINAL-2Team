"""
File    : backend/services/agents/fire/sub/review/compliance.py
Author  : 김민정
Create  : 2026-04-15
Description : 정제된 도면 데이터와 NFSC 기준을 비교하여 위반 사항을 진단합니다.

Modification History:
    - 2026-04-15 (김민정) : NFSC 기반 법규 준수 여부 진단 로직 구현 
"""

import json
import logging

class ComplianceAgent:
    def __init__(self, llm_client):
        """
        LLM 클라이언트를 주입받아 법규 준수 진단 에이전트를 초기화합니다.
        """
        self.llm_client = llm_client
        self.model = "qwen3.5-27b-qlora"

    async def check_rules(self, parsed_data: dict, nfsc_context: str) -> dict:
        """
        정제된 도면 데이터와 수집된 NFSC 법규 문맥을 비교하여 위반 리스트를 생성합니다.
        이 메서드는 WorkflowHandler의 리뷰 파이프라인 내에서 호출됩니다.
        """
        system_prompt = """
        당신은 NFSC(국가화재안전기준) 위반 진단 전문가입니다.
        제공된 [NFSC 기준]에 따라 [파싱된 도면 데이터]의 객체들을 검토하고 위반 사항을 리스트업하십시오.

        [출력 스키마]
        {
          "violations": 
          [
            {
              "equipment_id": "설비 ID",
              "violation_type": "유형 (예: SPACING_ERROR, RADIUS_ERROR)",
              "reference_rule": "근거 법규 문구",
              "current_value": "현재 측정값",
              "required_value": "기준값",
              "reason": "위반 사유 설명",
              "severity": "CRITICAL / WARNING",
              "x": 0.0,
              "y": 0.0
            }
          ]
        }"""

        user_prompt = f"""
        [NFSC 기준]:
        {nfsc_context}

        [파싱된 도면 데이터]:
        {json.dumps(parsed_data, ensure_ascii=False)}

        위 데이터를 분석하여 위반 사항을 JSON으로 출력하십시오.
        """

        try:
            # LLM을 통한 법규 준수 진단 실행
            response = self.llm_client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                response_format={"type": "json_object"}
            )

            result = json.loads(response.choices[0].message.content)
            return result
            
        except Exception as e:
            logging.error(f"[ComplianceAgent] 법규 진단 중 오류 발생: {str(e)}")
            return {"violations": []}