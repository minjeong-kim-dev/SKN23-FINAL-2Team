"""
File    : services/agents/sub/modification.py
Author  : 김지우
Create  : 2026-04-07
Description : LawAgent의 위반 리포트를 기반으로 설비의 새로운 좌표 및 제어 대안을 연산하는 에이전트

Modification History :
    - 2026-04-07 (김지우) : 초기 좌표 수정 및 대안 산출 로직 구현
"""

import json

class ModificationAgent:
    def __init__(self, llm_client=None):
        self.client = llm_client

    def calculate_fix(self, violation_context: list, current_layout: dict):
        fixes = []
        
        for violation in violation_context:
            target_id = violation.get("equipment_id")
            v_type = violation.get("violation_type")
            
            if v_type == "DISTANCE_ERROR":
                fix_action = self._calculate_new_position(violation, current_layout.get(target_id))
            elif v_type == "POWER_OVERLOAD":
                fix_action = self._suggest_power_control(violation)
            else:
                fix_action = {"action": "MANUAL_REVIEW", "reason": "자동 수정 범위를 벗어남"}
                
            fixes.append({
                "equipment_id": target_id,
                "proposed_fix": fix_action
            })
            
        return fixes

    def _calculate_new_position(self, violation, current_pos):
        if not current_pos:
            return {"action": "ERROR", "reason": "현재 도면에서 해당 설비의 좌표를 찾을 수 없음"}
        
        try:
            req_val = float(violation.get("required_value", "0").replace("mm", ""))
            cur_val = float(violation.get("current_value", "0").replace("mm", ""))
            
            diff = req_val - cur_val
            
            # X축 기준으로 부족한 이격 거리만큼 이동하는 기본 연산 (추후 벡터 연산으로 고도화)
            new_x = current_pos.get("x", 0) + diff
            
            return {
                "action": "MOVE",
                "new_coordinates": {"x": new_x, "y": current_pos.get("y", 0), "z": current_pos.get("z", 0)}
            }
        except Exception:
            return {"action": "ERROR", "reason": "좌표 수치 파싱 실패"}

    def _suggest_power_control(self, violation):
        # 전력 초과 시 대상 설비의 전원을 차단하거나 삭제하는 대안 반환
        return {
            "action": "REMOVE_OR_TURN_OFF",
            "reason": "가용 전력 초과로 인한 강제 제어"
        }