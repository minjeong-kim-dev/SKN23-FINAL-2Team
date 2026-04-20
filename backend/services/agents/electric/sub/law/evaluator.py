"""
File    : backend/services/agents/electric/sub/law/evaluator.py
Author  : 김지우
Description : Interpreter(LLM)가 추출한 수치 규칙과 실제 도면 데이터를 비교하여 KEC 위반 사항을 계산하는 파이썬 정밀 검증 엔진
"""

import math
import logging
from typing import List, Dict, Any

logger = logging.getLogger(__name__)

class EvaluatorAgent:
    def __init__(self):
        pass

    def check(self, mapped_entities: List[Dict[str, Any]], interpreted_rules: List[dict]) -> List[dict]:
        """
        매핑된 도면 데이터와 해석된 법규 규칙을 입력받아 위반(Violation) 목록을 반환합니다.
        """
        violations = []
        
        # 안전한 데이터 접근을 위해 딕셔너리로 변환 (예: equipments 내부)
        # mapped_entities 구조에 따라 조정 필요 (여기서는 리스트 안의 equipments 딕셔너리 가정)
        equipments = {}
        if mapped_entities and isinstance(mapped_entities[0], dict):
            equipments = mapped_entities[0].get("equipments", {})
        
        equipment_list = list(equipments.values())

        for rule in interpreted_rules:
            rule_type = rule.get("rule_type")
            target_type = rule.get("target_equipment_type", "").upper()
            
            # 1. 해당 규칙의 적용 대상 설비 필터링
            targets = [eq for eq in equipment_list if target_type in str(eq.get("name", "")).upper() 
                       or target_type in str(eq.get("properties", {}).get("labels", [])).upper()]

            for target in targets:
                # 2. 규칙 유형별 파이썬 정밀 검증 로직 라우팅
                if rule_type == "DISTANCE":
                    violation = self._check_distance(target, equipment_list, rule)
                    if violation: violations.append(violation)
                    
                elif rule_type == "CAPACITY":
                    violation = self._check_capacity(target, rule)
                    if violation: violations.append(violation)
                    
                # 기타 HEIGHT 등의 룰 추가 가능

        return violations

    def _check_distance(self, target: dict, all_equipments: list, rule: dict) -> dict:
        """이격 거리 규정 위반 검사 (예: 분전반 간 거리)"""
        target_pos = target.get("insert_point", {})
        if not target_pos: return None

        threshold = rule.get("threshold_value", 0.0)
        condition = rule.get("condition", "MIN")
        
        # 가장 가까운 다른 설비(벽면 등)와의 거리 계산 (단순 예시)
        min_actual_dist = float('inf')
        for other in all_equipments:
            if other.get("handle") == target.get("handle"): continue
            other_pos = other.get("insert_point", {})
            if not other_pos: continue
            
            dist = math.hypot(
                float(target_pos.get("x", 0)) - float(other_pos.get("x", 0)),
                float(target_pos.get("y", 0)) - float(other_pos.get("y", 0))
            )
            min_actual_dist = min(min_actual_dist, dist)

        # 위반 판별 로직
        is_violation = False
        if condition == "MIN" and min_actual_dist < threshold:
            is_violation = True
        elif condition == "MAX" and min_actual_dist > threshold:
            is_violation = True

        if is_violation:
            return {
                "object_id": target.get("handle"),
                "violation_type": "DISTANCE_ERROR",
                "reference_rule": rule.get("reference_text"),
                "current_value": f"{min_actual_dist:.1f}",
                "required_value": f"{threshold}",
                "reason": f"규정 거리({threshold}{rule.get('unit')})를 만족하지 못함. (현재 {min_actual_dist:.1f}{rule.get('unit')})"
            }
        return None

    def _check_capacity(self, target: dict, rule: dict) -> dict:
        """허용 전력/전류 규정 위반 검사 (추후 구현을 위한 플레이스홀더)"""
        # properties.spec_value 파싱 및 비교 로직 추가
        return None