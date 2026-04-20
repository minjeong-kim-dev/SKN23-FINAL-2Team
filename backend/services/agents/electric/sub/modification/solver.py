"""
File    : backend/services/agents/electric/sub/modification/solver.py
Author  : 김지우
Description : Planner의 전략과 Evaluator의 수치를 결합하여 최종 CAD 좌표를 산출하는 파이썬 엔진
"""

import logging
from typing import List, Dict, Any

logger = logging.getLogger(__name__)

class SolverAgent:
    def solve(self, plans: List[dict], violations: List[dict], equipments: Dict[str, Any]) -> List[dict]:
        solved_fixes = []
        
        # 위반 내역을 검색하기 쉽게 딕셔너리화
        violation_map = {v['object_id']: v for v in violations}

        for plan in plans:
            handle = plan['target_handle']
            violation = violation_map.get(handle)
            target_eq = equipments.get(handle)
            
            if not violation or not target_eq: continue

            current_pos = target_eq.get("insert_point", {"x": 0, "y": 0})
            action = plan['action_type']
            
            if action == "MOVE":
                # 필요한 이격 거리 계산 (예: '50mm'에서 숫자만 추출)
                try:
                    req_val = float(str(violation.get("required_value", "0")).replace("mm", ""))
                    cur_val = float(str(violation.get("current_value", "0")).replace("mm", ""))
                    gap = req_val - cur_val + 10.0 # 안전 마진 10mm 추가
                    
                    new_pos = current_pos.copy()
                    direction = plan.get("direction_hint", "RIGHT")
                    
                    if "RIGHT" in direction or "POSITIVE_X" in direction:
                        new_pos['x'] += gap
                    elif "LEFT" in direction or "NEGATIVE_X" in direction:
                        new_pos['x'] -= gap
                    # Y축 등 확장 가능
                    
                    solved_fixes.append({
                        "handle": handle,
                        "action": "MOVE",
                        "old_pos": current_pos,
                        "new_pos": new_pos,
                        "reason": plan['logic_reason']
                    })
                except Exception as e:
                    logger.error(f"Solver 좌표 계산 오류: {e}")

        return solved_fixes