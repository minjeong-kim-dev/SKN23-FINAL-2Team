"""
File    : backend/services/agents/piping/sub/action.py
Author  : 송주엽
Create  : 2026-04-09
Description : RevisionAgent의 수정 결과를 C# 클라이언트 제어용 JSON 명령으로 직렬화

Modification History :
    - 2026-04-09 (송주엽) : 제어용 JSON 명령 직렬화(Action) 로직 초안 작성
    - 2026-04-14 (송주엽) : RevisionAction enum 값과 매핑 일치, 누락 액션 처리 추가
"""
# z축 포함: 배관 도면에서도 설치 높이(고도) 축이 필요하므로 3D 좌표 유지

import json

from backend.services.agents.piping.schemas import RevisionAction


class ActionAgent:
    def generate_command(self, modifications: list) -> str:
        commands = []

        for mod in modifications:
            eq_id = mod.get("equipment_id")
            proposed_fix = mod.get("proposed_fix", {})
            action = proposed_fix.get("action")

            if action == RevisionAction.MOVE_ENTITY:
                commands.append({
                    "command_type": "MOVE_EQUIPMENT",
                    "parameters": {
                        "equipment_id": eq_id,
                        "target_position": proposed_fix.get("new_coordinates"),
                    },
                })
            elif action == RevisionAction.ADJUST_SLOPE:
                commands.append({
                    "command_type": "ADJUST_SLOPE",
                    "parameters": {
                        "equipment_id": eq_id,
                        "target_slope_pct": proposed_fix.get("target_slope_pct"),
                        "anchor_position": proposed_fix.get("anchor_position"),
                    },
                })
            elif action == RevisionAction.ADD_HANGER:
                commands.append({
                    "command_type": "ADD_HANGER",
                    "parameters": {
                        "equipment_id": eq_id,
                        "add_count": proposed_fix.get("add_count", 1),
                        "reference_spacing_mm": proposed_fix.get("reference_spacing_mm"),
                        "anchor_position": proposed_fix.get("anchor_position"),
                    },
                })
            elif action == RevisionAction.CHANGE_SIZE:
                commands.append({
                    "command_type": "CHANGE_PIPE_SIZE",
                    "parameters": {
                        "equipment_id": eq_id,
                        "required_size": proposed_fix.get("required_size"),
                        "current_size": proposed_fix.get("current_size"),
                        "equipment_position": proposed_fix.get("equipment_position"),
                    },
                })
            elif action == RevisionAction.REDUCE_PRESSURE:
                commands.append({
                    "command_type": "HIGHLIGHT_WARNING",
                    "parameters": {
                        "equipment_id": eq_id,
                        "message": proposed_fix.get("reason", "압력 초과 — 교체 또는 감압 필요"),
                    },
                })
            elif action == RevisionAction.ADD_INSULATION:
                commands.append({
                    "command_type": "ADD_INSULATION",
                    "parameters": {
                        "equipment_id": eq_id,
                        "required_thickness": proposed_fix.get("required_thickness"),
                        "current_thickness": proposed_fix.get("current_thickness"),
                        "equipment_position": proposed_fix.get("equipment_position"),
                    },
                })
            elif action == RevisionAction.ADD_FIRE_SEAL:
                commands.append({
                    "command_type": "ADD_FIRE_SEAL",
                    "parameters": {
                        "equipment_id": eq_id,
                        "reason": proposed_fix.get("reason", "관통부 방화충전 누락"),
                        "equipment_position": proposed_fix.get("equipment_position"),
                    },
                })
            elif action == RevisionAction.REPLACE_MATERIAL:
                commands.append({
                    "command_type": "REPLACE_MATERIAL",
                    "parameters": {
                        "equipment_id": eq_id,
                        "required_material": proposed_fix.get("required_material"),
                        "current_material": proposed_fix.get("current_material"),
                        "equipment_position": proposed_fix.get("equipment_position"),
                    },
                })
            elif action == RevisionAction.ADD_SEISMIC_HANGER:
                commands.append({
                    "command_type": "ADD_SEISMIC_HANGER",
                    "parameters": {
                        "equipment_id": eq_id,
                        "reason": proposed_fix.get("reason", "내진 지지 누락"),
                        "anchor_position": proposed_fix.get("anchor_position"),
                    },
                })
            elif action == RevisionAction.ADD_EXPANSION_JOINT:
                commands.append({
                    "command_type": "ADD_EXPANSION_JOINT",
                    "parameters": {
                        "equipment_id": eq_id,
                        "reason": proposed_fix.get("reason", "신축이음 누락"),
                        "equipment_position": proposed_fix.get("equipment_position"),
                    },
                })
            elif action == RevisionAction.MANUAL_REVIEW:
                commands.append({
                    "command_type": "HIGHLIGHT_WARNING",
                    "parameters": {
                        "equipment_id": eq_id,
                        "message": proposed_fix.get("reason", "수동 검토 필요"),
                    },
                })

        return json.dumps({"actions": commands}, ensure_ascii=False)
 