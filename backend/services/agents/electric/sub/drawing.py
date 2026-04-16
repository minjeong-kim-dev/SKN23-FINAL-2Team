"""
File    : services/agents/sub/drawing.py
Author  : 김지우
Create  : 2026-04-17
Description : 공통 상태인 PendingFix를 C# 클라이언트가 즉시 실행할 수 있는 명령어 JSON으로 직렬화 (Translator)
"""

import json

class DrawingAgent:
    def __init__(self):
        pass

    def generate_command(self, pending_fixes: list) -> str:
        """
        PendingFix 리스트를 받아 C# Action Command 형식으로 변환합니다.
        """
        commands = []
        
        for fix in pending_fixes:
            # state.py의 PendingFix 구조에 맞춰 데이터 추출
            eq_id = fix.get("handle") or fix.get("equipment_id") 
            action = fix.get("action")
            proposed_fix = fix.get("proposed_fix", {})
            
            if action == "MOVE":
                commands.append({
                    "command_type": "MOVE_EQUIPMENT",
                    "parameters": {
                        "equipment_id": eq_id,
                        "target_position": proposed_fix # {"x": ..., "y": ..., "z": ...}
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
                        "message": fix.get("description", "수동 검토가 필요합니다.")
                    }
                })
                
        return json.dumps({"actions": commands}, ensure_ascii=False)