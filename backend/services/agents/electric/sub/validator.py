"""
File    : backend/services/agents/electric/sub/validator.py
Author  : 김지우
Description : LLM(에이전트)이 제안한 도면 수정 사항의 물리적, 규격적 타당성 검증
"""
import math
import logging
from typing import List, Dict, Any

logger = logging.getLogger(__name__)

class SafetyValidator:
    def __init__(self, min_clearance_mm: float = 50.0):
        # 기기 간 최소 이격 거리 (물리적 간섭 기준)
        self.min_clearance = min_clearance_mm

    def validate_action_commands(self, proposed_actions: List[Dict[str, Any]], all_equipments: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        에이전트가 생성한 수정 커맨드(ActionCommand)를 C#으로 보내기 전에,
        좌표 충돌이나 논리적 오류가 없는지 좌뇌(Python)가 검증합니다.
        """
        validated_results = []
        
        for action in proposed_actions:
            # 1. 속성 및 색상 변경 등 물리적 이동이 없는 경우 무조건 통과
            command_type = action.get("command_type", "")
            if command_type in ["change_color", "change_cable_size", "update_attribute"]:
                action["is_valid"] = True
                validated_results.append(action)
                continue
                
            # 2. 객체 이동(Move) 커맨드가 있을 경우 간섭 체크
            if command_type == "move_object":
                new_pos = action.get("parameters", {}).get("new_position", {})
                handle = action.get("target_handle")
                
                is_safe, conflict_reason = self._check_clearance(handle, new_pos, all_equipments)
                
                action["is_valid"] = is_safe
                if not is_safe:
                    action["validation_error"] = conflict_reason
                    logger.warning(f"[Validator] Action blocked for {handle}: {conflict_reason}")
                
                validated_results.append(action)

        return validated_results

    def _check_clearance(self, target_handle: str, new_pos: dict, all_equipments: dict) -> tuple[bool, str]:
        if not new_pos or 'x' not in new_pos or 'y' not in new_pos:
            return False, "Invalid coordinate parameters."

        for other_handle, other_eq in all_equipments.items():
            if other_handle == target_handle: 
                continue
            
            other_pos = other_eq.get("insert_point", {})
            if not other_pos:
                continue
                
            dist = math.hypot(new_pos['x'] - other_pos.get('x', 0), 
                              new_pos['y'] - other_pos.get('y', 0))
            
            if dist < self.min_clearance:
                conflict_name = other_eq.get("name", "Unknown Entity")
                return False, f"Too close to {conflict_name} (Distance: {dist:.1f}mm < {self.min_clearance}mm)"
                
        return True, "Safe"