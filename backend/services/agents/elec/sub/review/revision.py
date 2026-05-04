"""
File    : backend/services/agents/electric/sub/review/revision.py
Author  : 김지우
Description : ComplianceAgent의 위반 리포트를 기반으로 전기 설비 수정 대안을 연산
"""

from backend.services.agents.elec.schemas import ElectricViolationType, RevisionAction
from backend.services.agents.elec.sub.geometry import calc_clearance_move_vector

_VIOLATION_ACTION_MAP: dict[str, str] = {
    ElectricViolationType.VOLTAGE_DROP_ERROR:        RevisionAction.CHANGE_CABLE_SIZE,
    ElectricViolationType.CABLE_AMPACITY_ERROR:      RevisionAction.CHANGE_CABLE_SIZE,
    ElectricViolationType.COLOR_MISMATCH_ERROR:      RevisionAction.CHANGE_COLOR,
    ElectricViolationType.CLEARANCE_DISTANCE_ERROR:  RevisionAction.MOVE_ENTITY,
    ElectricViolationType.BREAKER_CAPACITY_ERROR:    RevisionAction.CHANGE_BREAKER_CAPACITY,
    ElectricViolationType.CONDUIT_SIZE_ERROR:        RevisionAction.CHANGE_CONDUIT_SIZE,
    ElectricViolationType.GROUNDING_WIRE_ERROR:      RevisionAction.UPDATE_ATTRIBUTE,
    ElectricViolationType.DEVICE_NOT_CONNECTED:      RevisionAction.CONNECT_DEVICE,
    ElectricViolationType.WRONG_LAYER:               RevisionAction.FIX_LAYER,
    ElectricViolationType.DUPLICATE_SYMBOL:          RevisionAction.CLEANUP_DUPLICATE,
}

class RevisionAgent:
    def calculate_fix(self, violations: list, current_layout: dict) -> list:
        fixes = []
        for violation in violations:
            target_id = violation.get("equipment_id")
            v_type = violation.get("violation_type")
            current = current_layout.get(target_id, {})
            fix_action = self._dispatch(v_type, violation, current)
            fixes.append({"equipment_id": target_id, "proposed_fix": fix_action})
        return fixes

    def _dispatch(self, v_type: str, violation: dict, current: dict) -> dict:
        # 직접 조회 → str,Enum이므로 소문자 값이면 일치. LLM이 대/소문자를 섞을 경우를 위해 lower 폴백
        action = _VIOLATION_ACTION_MAP.get(v_type)
        if action is None:
            normalized = str(v_type or "").lower().strip()
            action = next(
                (val for key, val in _VIOLATION_ACTION_MAP.items() if str(key).lower() == normalized),
                RevisionAction.MANUAL_REVIEW,
            )

        handlers = {
            RevisionAction.CHANGE_CABLE_SIZE:       self._change_cable_size,
            RevisionAction.CHANGE_COLOR:            self._change_color,
            RevisionAction.CHANGE_BREAKER_CAPACITY: self._change_breaker_capacity,
            RevisionAction.CHANGE_CONDUIT_SIZE:     self._change_conduit_size,
            RevisionAction.MOVE_ENTITY:             self._move_entity,
            RevisionAction.UPDATE_ATTRIBUTE:        self._update_attribute,
            RevisionAction.CONNECT_DEVICE:          self._connect_device,
            RevisionAction.FIX_LAYER:               self._fix_layer,
            RevisionAction.CLEANUP_DUPLICATE:       self._cleanup_duplicate,
        }
        handler = handlers.get(action)
        if handler:
            return handler(violation, current)
        return {"action": RevisionAction.MANUAL_REVIEW, "reason": "자동 수정 범위를 벗어남"}

    @staticmethod
    def _change_cable_size(violation: dict, current: dict) -> dict:
        return {
            "action": RevisionAction.CHANGE_CABLE_SIZE,
            "required_size": violation.get("required_value"),
            "current_size": violation.get("current_value"),
            "equipment_position": current,
        }

    @staticmethod
    def _change_color(violation: dict, current: dict) -> dict:
        return {
            "action": RevisionAction.CHANGE_COLOR,
            "required_color": violation.get("required_value"),
            "equipment_position": current,
        }

    @staticmethod
    def _change_breaker_capacity(violation: dict, current: dict) -> dict:
        return {
            "action": RevisionAction.CHANGE_BREAKER_CAPACITY,
            "required_capacity": violation.get("required_value"),
            "equipment_position": current,
        }

    @staticmethod
    def _change_conduit_size(violation: dict, current: dict) -> dict:
        return {
            "action": RevisionAction.CHANGE_CONDUIT_SIZE,
            "required_size": violation.get("required_value"),
            "equipment_position": current,
        }

    @staticmethod
    def _move_entity(violation: dict, current: dict) -> dict:
        # geometry 데이터가 충분하면 이동 벡터를 자동 계산한다
        # 다양한 키명을 순서대로 시도
        _SEP_KEYS     = ("separation_drawing", "current_sep_mm", "distance", "actual_distance", "current_value")
        _MIN_SEP_KEYS = ("min_clearance", "required_clearance", "required_sep_mm", "required_value")

        def _get_first(d: dict, keys: tuple):
            for k in keys:
                v = d.get(k)
                if v is not None:
                    return v
            return None

        current_sep  = _get_first(violation, _SEP_KEYS)
        required_sep = _get_first(violation, _MIN_SEP_KEYS)
        target_bbox = violation.get("target_bbox")
        ref_bbox = violation.get("ref_bbox")

        try:
            current_sep_f  = float(current_sep)
            required_sep_f = float(required_sep)
        except (TypeError, ValueError):
            current_sep_f = required_sep_f = None

        if (
            target_bbox and ref_bbox
            and current_sep_f is not None
            and required_sep_f is not None
            and required_sep_f > current_sep_f
        ):
            def _to_tuple(b):
                if isinstance(b, dict):
                    if "x1" in b:
                        return (float(b["x1"]), float(b["y1"]), float(b["x2"]), float(b["y2"]))
                    if "min_x" in b:
                        return (float(b["min_x"]), float(b["min_y"]), float(b["max_x"]), float(b["max_y"]))
                return None

            t_tup = _to_tuple(target_bbox)
            r_tup = _to_tuple(ref_bbox)
            if t_tup and r_tup:
                dx, dy = calc_clearance_move_vector(t_tup, r_tup, current_sep_f, required_sep_f)
                return {
                    "action":   RevisionAction.MOVE_ENTITY,
                    "delta_x":  dx,
                    "delta_y":  dy,
                    "reason":   f"이격거리 자동 보정 (현재 {current_sep_f:.0f}mm → 목표 {required_sep_f:.0f}mm)",
                    "auto_fix": {"type": "MOVE", "delta_x": dx, "delta_y": dy},
                }

        return {
            "action": RevisionAction.MANUAL_REVIEW,
            "reason": f"이격거리 위반 (요구: {required_sep}) — geometry 정보 부족, 수동 검토 필요",
        }

    @staticmethod
    def _update_attribute(violation: dict, current: dict) -> dict:
        return {
            "action": RevisionAction.UPDATE_ATTRIBUTE,
            "reason": violation.get("reason", "속성값 변경 필요"),
            "new_value": violation.get("required_value"),
            "equipment_position": current,
        }

    @staticmethod
    def _connect_device(violation: dict, current: dict) -> dict:
        return {
            "action":        RevisionAction.CONNECT_DEVICE,
            "device_handle": violation.get("object_id"),
            "panel_handle":  violation.get("panel_handle"),
            "circuit":       violation.get("circuit") or violation.get("required_value"),
            "reason":        violation.get("reason", "기기 미연결 — 회로 연결 필요"),
            "auto_fix": {
                "type":          "connect_device",
                "device_handle": violation.get("object_id"),
                "panel_handle":  violation.get("panel_handle"),
                "circuit":       violation.get("circuit") or violation.get("required_value"),
            },
        }

    @staticmethod
    def _fix_layer(violation: dict, current: dict) -> dict:
        return {
            "action":         RevisionAction.FIX_LAYER,
            "current_layer":  violation.get("current_value"),
            "standard_layer": violation.get("required_value"),
            "reason":         violation.get("reason", "비표준 레이어 — 표준 레이어로 변경 필요"),
            "auto_fix": {
                "type":      "LAYER",
                "new_layer": violation.get("required_value") or "",
            },
        }

    @staticmethod
    def _cleanup_duplicate(violation: dict, current: dict) -> dict:
        dup_handles = violation.get("duplicate_handles") or []
        keep   = dup_handles[0] if dup_handles else violation.get("object_id")
        remove = dup_handles[1] if len(dup_handles) > 1 else None
        return {
            "action":        RevisionAction.CLEANUP_DUPLICATE,
            "keep_handle":   keep,
            "remove_handle": remove,
            "reason":        violation.get("reason", "중복 심볼 감지 — 하나 제거 필요"),
            "auto_fix": {
                "type":          "cleanup_duplicate",
                "keep_handle":   keep,
                "remove_handle": remove,
            },
        }
