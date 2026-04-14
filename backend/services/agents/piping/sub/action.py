"""
File    : backend/services/agents/piping/sub/action.py
Author  : 송주엽
Create  : 2026-04-09
Description : RevisionAgent의 수정 결과를 C# 클라이언트 제어용 JSON 명령으로 직렬화

Modification History :
    - 2026-04-09 (송주엽) : 제어용 JSON 명령 직렬화(Action) 로직 초안 작성
"""
# z축 포함: 배관 도면에서도 설치 높이(고도) 축이 필요하므로 3D 좌표 유지

import json


class ActionAgent:
    def generate_command(self, modifications: list) -> str:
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
                        "target_position": proposed_fix.get("new_coordinates"),
                    },
                })
            elif action == "ADJUST_SLOPE":
                commands.append({
                    "command_type": "ADJUST_SLOPE",
                    "parameters": {
                        "equipment_id": eq_id,
                        "target_slope_pct": proposed_fix.get("target_slope_pct"),
                        "anchor_position": proposed_fix.get("anchor_position"),
                    },
                })
            elif action == "REPLACE_OR_REDUCE_PRESSURE":
                commands.append({
                    "command_type": "HIGHLIGHT_WARNING",
                    "parameters": {
                        "equipment_id": eq_id,
                        "message": proposed_fix.get("reason", "압력 초과 — 교체 또는 감압 필요"),
                    },
                })
            elif action == "MANUAL_REVIEW":
                commands.append({
                    "command_type": "HIGHLIGHT_WARNING",
                    "parameters": {
                        "equipment_id": eq_id,
                        "message": proposed_fix.get("reason", "수동 검토 필요"),
                    },
                })

        return json.dumps({"actions": commands}, ensure_ascii=False)
