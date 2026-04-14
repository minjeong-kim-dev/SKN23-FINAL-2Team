"""
File    : backend/services/agents/piping/sub/review/revision.py
Author  : 송주엽
Create  : 2026-04-09
Description : ComplianceAgent의 위반 리포트를 기반으로 배관 설비 수정 대안을 연산
              위반 타입 → 수정 액션 매핑 기준으로 결과를 반환합니다.

Modification History :
    - 2026-04-09 (송주엽) : 위반 사항 기반 대안/수정 액션 계산 로직 초안 작성
"""

from backend.services.agents.piping.schemas import PipingViolationType, RevisionAction


# 위반 타입 → 1차 수정 액션 매핑
_VIOLATION_ACTION_MAP: dict[str, str] = {
    PipingViolationType.DISTANCE_ERROR:             RevisionAction.MOVE_ENTITY,
    PipingViolationType.HANGER_SPACING_ERROR:       RevisionAction.ADD_HANGER,
    PipingViolationType.SLOPE_ERROR:                RevisionAction.ADJUST_SLOPE,
    PipingViolationType.VALVE_POSITION_ERROR:       RevisionAction.MOVE_ENTITY,
    PipingViolationType.PRESSURE_OVERLOAD:          RevisionAction.REDUCE_PRESSURE,
    PipingViolationType.PIPE_SIZE_MISMATCH:         RevisionAction.CHANGE_SIZE,
    PipingViolationType.INSULATION_THICKNESS_ERROR: RevisionAction.ADD_INSULATION,
    PipingViolationType.FIRE_PENETRATION_ERROR:     RevisionAction.ADD_FIRE_SEAL,
    PipingViolationType.MATERIAL_MISMATCH:          RevisionAction.REPLACE_MATERIAL,
    PipingViolationType.SEISMIC_SUPPORT_ERROR:      RevisionAction.ADD_SEISMIC_HANGER,
    PipingViolationType.EXPANSION_JOINT_MISSING:    RevisionAction.ADD_EXPANSION_JOINT,
}


class RevisionAgent:
    def calculate_fix(self, violations: list, current_layout: dict) -> list:
        """
        위반 항목마다 수정 액션을 결정하고 좌표·파라미터를 반환합니다.
        current_layout: {equipment_id: {x, y, z, ...}} 형태
        """
        fixes = []
        for violation in violations:
            target_id = violation.get("equipment_id")
            v_type = violation.get("violation_type")
            current = current_layout.get(target_id, {})
            fix_action = self._dispatch(v_type, violation, current)
            fixes.append({"equipment_id": target_id, "proposed_fix": fix_action})
        return fixes

    def _dispatch(self, v_type: str, violation: dict, current: dict) -> dict:
        action = _VIOLATION_ACTION_MAP.get(v_type, RevisionAction.MANUAL_REVIEW)

        handlers = {
            RevisionAction.MOVE_ENTITY:         self._move_entity,
            RevisionAction.ADJUST_SLOPE:        self._adjust_slope,
            RevisionAction.ADD_HANGER:          self._add_hanger,
            RevisionAction.CHANGE_SIZE:         self._change_size,
            RevisionAction.REDUCE_PRESSURE:     self._reduce_pressure,
            RevisionAction.ADD_INSULATION:      self._add_insulation,
            RevisionAction.ADD_FIRE_SEAL:       self._add_fire_seal,
            RevisionAction.REPLACE_MATERIAL:    self._replace_material,
            RevisionAction.ADD_SEISMIC_HANGER:  self._add_seismic_hanger,
            RevisionAction.ADD_EXPANSION_JOINT: self._add_expansion_joint,
        }
        handler = handlers.get(action)
        if handler:
            return handler(violation, current)
        return {"action": RevisionAction.MANUAL_REVIEW, "reason": "자동 수정 범위를 벗어남"}

    @staticmethod
    def _move_entity(violation: dict, current: dict) -> dict:
        # 이격거리 위반은 이동 방향을 도면 컨텍스트 없이 판단할 수 없으므로 수동 검토로 위임
        return {
            "action": RevisionAction.MANUAL_REVIEW,
            "reason": (
                f"이격거리 위반 (현재: {violation.get('current_value')}, "
                f"요구: {violation.get('required_value')}) — 이동 방향 판단 불가, 수동 검토 필요"
            ),
        }

    @staticmethod
    def _adjust_slope(violation: dict, current: dict) -> dict:
        try:
            req = float(str(violation.get("required_value", "0")).replace("%", "").strip())
            return {
                "action": RevisionAction.ADJUST_SLOPE,
                "target_slope_pct": req,
                "anchor_position": current,
            }
        except Exception:
            return {"action": RevisionAction.MANUAL_REVIEW, "reason": "기울기 수치 파싱 실패"}

    @staticmethod
    def _add_hanger(violation: dict, current: dict) -> dict:
        try:
            req = float(str(violation.get("required_value", "0")).replace("mm", "").strip())
            cur = float(str(violation.get("current_value", "0")).replace("mm", "").strip())
            count = max(1, int((cur - req) // req))
            return {
                "action": RevisionAction.ADD_HANGER,
                "add_count": count,
                "reference_spacing_mm": req,
                "anchor_position": current,
            }
        except Exception:
            return {"action": RevisionAction.ADD_HANGER, "add_count": 1, "anchor_position": current}

    @staticmethod
    def _change_size(violation: dict, current: dict) -> dict:
        return {
            "action": RevisionAction.CHANGE_SIZE,
            "required_size": violation.get("required_value"),
            "current_size": violation.get("current_value"),
            "equipment_position": current,
        }

    @staticmethod
    def _reduce_pressure(violation: dict, current: dict) -> dict:
        return {
            "action": RevisionAction.REDUCE_PRESSURE,
            "reason": f"압력 초과: {violation.get('current_value')} → {violation.get('required_value')} 이하 필요",
        }

    @staticmethod
    def _add_insulation(violation: dict, current: dict) -> dict:
        return {
            "action": RevisionAction.ADD_INSULATION,
            "required_thickness": violation.get("required_value"),
            "current_thickness": violation.get("current_value"),
            "equipment_position": current,
        }

    @staticmethod
    def _add_fire_seal(violation: dict, current: dict) -> dict:
        return {
            "action": RevisionAction.ADD_FIRE_SEAL,
            "reason": violation.get("reason", "관통부 방화충전 누락"),
            "equipment_position": current,
        }

    @staticmethod
    def _replace_material(violation: dict, current: dict) -> dict:
        return {
            "action": RevisionAction.REPLACE_MATERIAL,
            "required_material": violation.get("required_value"),
            "current_material": violation.get("current_value"),
            "equipment_position": current,
        }

    @staticmethod
    def _add_seismic_hanger(violation: dict, current: dict) -> dict:
        return {
            "action": RevisionAction.ADD_SEISMIC_HANGER,
            "reason": violation.get("reason", "내진 지지 누락"),
            "anchor_position": current,
        }

    @staticmethod
    def _add_expansion_joint(violation: dict, current: dict) -> dict:
        return {
            "action": RevisionAction.ADD_EXPANSION_JOINT,
            "reason": violation.get("reason", "신축이음 누락"),
            "equipment_position": current,
        }
