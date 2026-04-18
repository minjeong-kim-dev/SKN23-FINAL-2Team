"""
File    : backend/services/agents/fire/sub/review/revision.py
Author  : 김민정
Create  : 2026-04-15
Description : 위반 사항에 대해 구체적인 수정 대안(좌표 이동 등)을 제시합니다.

Modification History:
    - 2026-04-15 (김민정) : 위반 사항 해소를 위한 AI 기반 수정 제안 로직 구현
    - 2026-04-18 (김지우) : llm_service 연동으로 리팩터링
"""

import json
import logging
from backend.services.llm_service import generate_answer  # ✨ 통합 LLM 서비스 임포트

class RevisionAgent:
    def __init__(self, llm_client=None):
        pass # 더 이상 주입된 클라이언트 사용 안함

    async def suggest_fixes(self, violations: list) -> list:
        """
        진단된 위반 리스트를 분석하여 설비 재배치 등의 구체적인 기술적 수정 대안을 생성합니다.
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
            # ✨ llm_service 사용
            result = await generate_answer(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                response_format={"type": "json_object"}
            )
            return result.get("fixes", [])
            
        except Exception as e:
            logging.error(f"[RevisionAgent] 수정 제안 생성 중 오류 발생: {str(e)}")
            return []