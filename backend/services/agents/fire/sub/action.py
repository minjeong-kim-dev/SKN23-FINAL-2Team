"""
File    : backend/services/agents/fire/sub/action.py
Author  : 김민정
Create  : 2026-04-15
Description : 최종 수정 명령을 JSON 형식으로 생성하여 C# CAD 클라이언트로 전송 대기합니다.

Modification History:
    - 2026-04-15 (김민정) : CAD 제어 명령 생성 및 전송 인터페이스 구현
"""

import json
import logging
from langchain.tools import tool

@tool
def call_action_agent(action_data: str) -> str:
    """
    분석된 위반사항에 대해 도면 수정 명령(RevCloud, 마킹 등)을 생성하여 C# 클라이언트로 전송 대기합니다.
    수정 대상 및 명령 정보를 포함한 JSON 데이터 문자열을 입력으로 받습니다.
    """
    agent = ActionAgent()
    result = agent.execute(action_data)
    return json.dumps(result, ensure_ascii=False)

class ActionAgent:
    def execute(self, action_data: str | list) -> dict:
        """
        수정 제안 데이터를 C# CAD 클라이언트가 인식할 수 있는 JSON 제어 명령으로 변환합니다.
        """
        if isinstance(action_data, str):
            try:
                action_data = json.loads(action_data)
            except json.JSONDecodeError:
                logging.error("[ActionAgent] 제어 데이터 파싱 실패: 유효하지 않은 JSON 형식")
                return {
                    "status": "error",
                    "message": "수정 명령 생성 중 오류가 발생했습니다. 데이터 형식을 확인해주세요.",
                    "commands": []
                }
        
        commands = action_data if isinstance(action_data, list) else [action_data]
        
        return {
            "status": "ready",
            "commands": commands,
            "message": f"총 {len(commands)}개의 수정 명령이 준비되었습니다. CAD 클라이언트에서 실행 버튼을 눌러주세요."
        }
