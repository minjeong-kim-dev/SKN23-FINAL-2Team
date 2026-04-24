"""
File    : backend/services/agents/fire/sub/action.py
Author  : 김민정
Create  : 2026-04-15
Description : 최종 수정 명령을 JSON 형식으로 생성하여 C# CAD 클라이언트로 전송 대기합니다.

Modification History:
    - 2026-04-15 (김민정) : CAD 제어 명령 생성 및 전송 인터페이스 구현
    - 2026-04-19 (김민정) : 도면을 수정(이동, 추가, 삭제)하기 위한 CAD 프로그램용 지시서 작성 기능 구현
"""

import json
import logging
from langchain_core.tools import tool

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
        
        # fixes 리스트 또는 단일 fix 객체 처리
        fixes = action_data if isinstance(action_data, list) else [action_data]
        commands = []

        for fix in fixes:
            eq_id = fix.get("equipment_id")
            proposed = fix.get("proposed_fix") or {}
            action = str(proposed.get("action") or "").upper()
            reason = proposed.get("reason", "소방 규준 위반에 따른 수정 요청")

            if action == "MOVE":
                commands.append({
                    "command_type": "MOVE_EQUIPMENT",
                    "parameters": {
                        "equipment_id": eq_id,
                        "target_position": {
                            "x": proposed.get("new_x"),
                            "y": proposed.get("new_y"),
                            "z": proposed.get("new_z", 0.0)
                        },
                        "reason": reason
                    }
                })
            elif action == "ADD":
                commands.append({
                    "command_type": "ADD_EQUIPMENT",
                    "parameters": {
                        "equipment_type": proposed.get("equipment_type"),
                        "position": {
                            "x": proposed.get("new_x"),
                            "y": proposed.get("new_y"),
                            "z": proposed.get("new_z", 0.0)
                        },
                        "reason": reason
                    }
                })
            elif action == "DELETE":
                commands.append({
                    "command_type": "DELETE_EQUIPMENT",
                    "parameters": {
                        "equipment_id": eq_id,
                        "reason": reason
                    }
                })
            else:
                # 기본적으로 경고 마킹(RevCloud 등) 명령 생성
                commands.append({
                    "command_type": "HIGHLIGHT_WARNING",
                    "parameters": {
                        "equipment_id": eq_id,
                        "message": reason,
                        "action_required": action or "CHECK"
                    }
                })
        
        return {
            "status": "ready",
            "commands": commands,
            "message": f"총 {len(commands)}개의 소방 설계 수정 명령이 생성되었습니다. CAD 클라이언트에서 실행 버튼을 눌러주세요."
        }
