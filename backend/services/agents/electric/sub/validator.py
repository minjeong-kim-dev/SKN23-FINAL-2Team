"""
File    : backend/services/agents/electric/sub/validator.py
Author  : 김지우
Description : 수정된 좌표가 다른 설비와 간섭(Clash)을 일으키는지 최종 확인하는 검증 모듈
"""

import math
from typing import List, Dict, Any

class SafetyValidator:
    def __init__(self, min_clearance=50.0):
        self.min_clearance = min_clearance # 기기 간 최소 물리적 간섭 기준

    def validate_fixes(self, solved_fixes: List[dict], all_equipments: Dict[str, Any]) -> List[dict]:
        validated_results = []
        
        for fix in solved_fixes:
            new_pos = fix['new_pos']
            handle = fix['handle']
            is_safe = True
            conflict_target = None

            # 모든 다른 설비와 거리 체크
            for other_handle, other_eq in all_equipments.items():
                if other_handle == handle: continue
                
                other_pos = other_eq.get("insert_point", {})
                dist = math.hypot(new_pos['x'] - other_pos.get('x', 0), 
                                  new_pos['y'] - other_pos.get('y', 0))
                
                if dist < self.min_clearance:
                    is_safe = False
                    conflict_target = other_eq.get("name")
                    break
            
            fix['is_valid'] = is_safe
            if not is_safe:
                fix['validation_error'] = f"수정 위치가 {conflict_target}와 너무 가까움 (간섭 발생)"
            
            validated_results.append(fix)
            
        return validated_results