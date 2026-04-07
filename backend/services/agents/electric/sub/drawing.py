"""
File    : services/agents/sub/drawing.py
Author  : 김지우
Create  : 2026-04-07
Description : 수정 에이전트의 연산 결과를 C# 클라이언트 제어용 JSON 명령으로 직렬화

Modification History :
    - 2026-04-07 (김지우) : 초기 C# 제어 명령 직렬화 로직 구현
"""
# z축 포함 : 2D 평면이어도 설치 높이라는 축이 있을 가능성을 고려해 z축 포함했음.

import json

class DrawingAgent:
    def __init__(self):
        pass

    def generate_command(self, modifications: list):
        commands = []
        
        for mod in modifications:
            eq_id = mod.get("equipment_id")
            proposed_fix = mod.get("proposed_fix", {})
            action = proposed_fix.get("action")
            
            if action == "MOVE":
                commands.append({
                    "command_type": "MOVE_EQUIPMENT",
                    "parameters": {
                        "equipment_id": eq_id,
                        "target_position": proposed_fix.get("new_coordinates")
                    }
                })
            elif action in ["REMOVE_OR_TURN_OFF", "REMOVE"]:
                commands.append({
                    "command_type": "REMOVE_EQUIPMENT",
                    "parameters": {
                        "equipment_id": eq_id
                    }
                })
            elif action == "MANUAL_REVIEW":
                commands.append({
                    "command_type": "HIGHLIGHT_WARNING",
                    "parameters": {
                        "equipment_id": eq_id,
                        "message": proposed_fix.get("reason", "수동 검토 필요")
                    }
                })
                
        return json.dumps({"actions": commands}, ensure_ascii=False)