"""
File    : backend/services/agents/fire/sub/review/revision.py
Author  : 김민정
Create  : 2026-04-15
Description : 위반 사항에 대해 구체적인 수정 대안(좌표 이동 등)을 제시합니다.

Modification History:
    - 2026-04-15 (김민정) : 위반 사항 해소를 위한 AI 기반 수정 제안 로직 구현
"""

import json
import logging

class RevisionAgent:
    def __init__(self, llm_client):
        """
        LLM 클라이언트를 주입받아 수정 제안 에이전트를 초기화합니다.
        """
        self.llm_client = llm_client
        self.model = "qwen3.5-27b-qlora"

    async def suggest_fixes(self, violations: list) -> list:
        """
        진단된 위반 리스트를 분석하여 설비 재배치 등의 구체적인 기술적 수정 대안을 생성합니다.
        이 메서드는 WorkflowHandler의 리뷰 파이프라인 내에서 호출됩니다.
        """
        if not violations:
            return []

        system_prompt = """
        당신은 소방 설계 수정 전문가입니다.
        제공된 [위반 사항]을 분석하여 이를 NFSC 기준에 맞게 해결하기 위한 구체적인 수정 액션(MOVE, ADD, DELETE, CHANGE)을 제안하십시오.

        [출력 스키마]
        {
          "fixes": 
          [
            {
              "equipment_id": "설비 ID",
              "proposed_fix": {
                "action": "MOVE / ADD / DELETE / CHANGE",
                "new_x": 0.0,
                "new_y": 0.0,
                "reason": "수정 제안 근거 및 법규 준수 설명"
              }
            }
          ]
        }"""

        user_prompt = f"[위반 사항 리스트]:\n{json.dumps(violations, ensure_ascii=False)}"

        try:
            # LLM을 통한 수정 제안 생성
            response = self.llm_client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                response_format={"type": "json_object"}
            )

            result = json.loads(response.choices[0].message.content)
            return result.get("fixes", [])
            
        except Exception as e:
            logging.error(f"[RevisionAgent] 수정 제안 생성 중 오류 발생: {str(e)}")
            return []