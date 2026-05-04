"""
File    : backend/services/agents/elec/sub/deterministic_checker.py
Author  : 김지우
Create  : 2026-04-28
Modified: 2026-05-04
Description :
  LLM에 의존하지 않는 확정적(코드 기반) 전기 위반 검출기.
"""

from __future__ import annotations

import logging
from typing import Any

_log = logging.getLogger(__name__)

_CB_MIN_SQ: dict[int, float] = {
    10: 1.5,
    15: 1.5,
    16: 1.5,
    20: 2.5,
    25: 4.0,
    30: 6.0,
    32: 6.0,
    40: 10.0,
    50: 16.0,
    63: 25.0,
    80: 35.0,
    100: 50.0,
    125: 70.0,
    160: 95.0,
    200: 120.0,
}

_MAX_DEVICES_PER_CIRCUIT = 20
_MAX_SINGLE_CIRCUIT_LEN_MM = 30_000
_OVERLAP_TOL = 5.0


def run_deterministic_checks(
    elements: list[dict],
    extracted_attrs: dict[str, dict],
    topology: dict,
    unit_factor: float = 1.0,
) -> list[dict]:
    violations: list[dict] = []

    # 1. 단선
    for seg in topology.get("broken_segments", []):
        violations.append({
            "object_id": seg.get("handle_a", ""),
            "violation_type": "open_circuit_error",
            "reason": (
                f"전선 단선 감지: {seg['handle_a']}↔{seg['handle_b']} 사이 "
                f"{seg['gap_mm']}mm 끊어짐"
            ),
            "legal_reference": "KEC 232 배선의 시설",
            "suggestion": "끊어진 전선을 연결하십시오.",
            "current_value": f"끊어진 간격 {seg['gap_mm']}mm",
            "required_value": "0mm (연속 연결)",
            "midpoint": seg.get("midpoint"),
        })

    # 2. 전압 속성 모순
    for bh, attrs in extracted_attrs.items():
        v = attrs.get("voltage_v")
        v_alt = attrs.get("voltage_alt_v")
        if v and v_alt and abs(v - v_alt) > 100:
            if min(v, v_alt) < 300 and max(v, v_alt) >= 380:
                violations.append({
                    "object_id": bh,
                    "violation_type": "voltage_mismatch",
                    "reason": (
                        f"블록 {bh}에 단상({min(v, v_alt):.0f}V)과 "
                        f"3상({max(v, v_alt):.0f}V) 전압이 동시 표기됨"
                    ),
                    "legal_reference": "KEC 232.29 전압강하",
                    "suggestion": "정격 전압을 단일 값으로 수정하십시오.",
                    "current_value": f"{v}V / {v_alt}V",
                    "required_value": "단일 정격 전압",
                })

    # 3. 전선 굵기 vs 차단기 용량 불일치
    for bh, attrs in extracted_attrs.items():
        sq = attrs.get("cable_sqmm")
        cb = attrs.get("circuit_breaker_a")

        if not (sq and cb):
            continue

        try:
            sq_val = float(sq)
            cb_val = int(float(cb))
        except (TypeError, ValueError):
            continue

        closest_cb = min(_CB_MIN_SQ.keys(), key=lambda k: abs(k - cb_val))
        min_sq = _CB_MIN_SQ.get(closest_cb, 0)

        if sq_val < min_sq:
            violations.append({
                "object_id": bh,
                "violation_type": "undersized_cable",
                "reason": (
                    f"차단기 {cb_val}A에 대한 최소 전선 굵기는 {min_sq}SQ이나, "
                    f"현재 {sq_val}SQ 배선이 사용됨"
                ),
                "legal_reference": "KEC 232.3 전선의 허용전류",
                "suggestion": f"전선 굵기를 {min_sq}SQ 이상으로 교체하십시오.",
                "current_value": f"{sq_val}SQ",
                "required_value": f"≥{min_sq}SQ (차단기 {cb_val}A 기준)",
            })

    # 4. 과밀 분기 회로
    # topology.py에서 추가된 connected_devices 기준으로 검사해야 함.
    # handles는 전선 LINE 개수이므로 기기 수로 보면 오검출 가능.
    for run in topology.get("circuit_runs", []):
        device_count = len(run.get("connected_devices", []))

        if device_count > _MAX_DEVICES_PER_CIRCUIT:
            panel_list = run.get("connected_panels", [])
            violations.append({
                "object_id": panel_list[0] if panel_list else run.get("run_id", ""),
                "violation_type": "overcrowded_circuit",
                "reason": (
                    f"1개 분기 회로에 전기기기 {device_count}개 연결됨 "
                    f"(권장 최대 {_MAX_DEVICES_PER_CIRCUIT}개)"
                ),
                "legal_reference": "KEC 220.11 분기회로의 시설",
                "suggestion": "회로를 분할하여 부하를 나누십시오.",
                "current_value": f"{device_count}개 기기",
                "required_value": f"≤{_MAX_DEVICES_PER_CIRCUIT}개/회로",
            })

    # 5. 단일 회로 배선 과다
    for run in topology.get("circuit_runs", []):
        total_mm = run.get("total_length_mm") or (
            run.get("total_length", 0) * unit_factor
        )
        voltage = run.get("voltage", 0)

        if voltage and 200 <= voltage <= 240 and total_mm > _MAX_SINGLE_CIRCUIT_LEN_MM:
            violations.append({
                "object_id": run.get("run_id", ""),
                "violation_type": "excessive_circuit_length",
                "reason": (
                    f"단상 220V 회로 배선 총 길이 {total_mm / 1000:.1f}m — "
                    f"전압강하 우려 (권장 최대 {_MAX_SINGLE_CIRCUIT_LEN_MM / 1000:.0f}m)"
                ),
                "legal_reference": "KEC 232.29 전압강하",
                "suggestion": "중간 분전반 추가 또는 전선 굵기를 늘리십시오.",
                "current_value": f"{total_mm / 1000:.1f}m",
                "required_value": f"≤{_MAX_SINGLE_CIRCUIT_LEN_MM / 1000:.0f}m",
            })

    # 6. 전기기기 bbox 중복 배치
    # 원본 elements는 삭제하지 않고, block_overlap 검사 대상만 전기 블록으로 제한.
    block_entities = [
        e for e in elements
        if str(e.get("raw_type") or e.get("type") or "").upper() in ("INSERT", "BLOCK")
        and e.get("bbox")
        and _is_elec_block(e)
    ]

    reported_pairs: set[frozenset] = set()

    for i in range(len(block_entities)):
        bi = block_entities[i]
        bbox_i = _bbox(bi)
        if not bbox_i:
            continue

        for j in range(i + 1, len(block_entities)):
            bj = block_entities[j]
            bbox_j = _bbox(bj)
            if not bbox_j:
                continue

            if _overlaps(bbox_i, bbox_j, _OVERLAP_TOL / max(unit_factor, 1e-9)):
                hi = str(bi.get("handle") or "")
                hj = str(bj.get("handle") or "")

                key = frozenset({hi, hj})
                if key in reported_pairs:
                    continue

                reported_pairs.add(key)
                violations.append({
                    "object_id": hi,
                    "violation_type": "block_overlap",
                    "reason": (
                        f"전기기기 {hi}와 {hj}의 배치 영역이 겹침 — 설계 충돌 가능성"
                    ),
                    "legal_reference": "KEC 211 전기기기 설치 일반",
                    "suggestion": "겹치는 기기 중 하나를 이동하거나 삭제하십시오.",
                    "current_value": "bbox 겹침",
                    "required_value": "비중첩 배치",
                })

    _log.info(
        "[DeterministicChecker] 확정적 위반 %d건 "
        "(broken=%d, voltage=%d, cable=%d, crowd=%d, length=%d, overlap=%d)",
        len(violations),
        len(topology.get("broken_segments", [])),
        sum(1 for v in violations if v["violation_type"] == "voltage_mismatch"),
        sum(1 for v in violations if v["violation_type"] == "undersized_cable"),
        sum(1 for v in violations if v["violation_type"] == "overcrowded_circuit"),
        sum(1 for v in violations if v["violation_type"] == "excessive_circuit_length"),
        sum(1 for v in violations if v["violation_type"] == "block_overlap"),
    )

    return violations


def _is_elec_block(e: dict) -> bool:
    """block_overlap 검사 대상이 되는 전기 블록인지 판단."""
    if str(e.get("domain") or "").upper() == "ELEC":
        return True

    if e.get("category"):
        return True

    elec_attrs = e.get("elec_attrs") or {}
    if isinstance(elec_attrs, dict) and elec_attrs.get("category"):
        return True

    name = " ".join([
        str(e.get("effective_name") or ""),
        str(e.get("block_name") or ""),
        str(e.get("layer") or ""),
        str(e.get("type") or ""),
    ]).upper()

    elec_keywords = (
        "LIGHT", "LAMP", "EXIT", "SWITCH", "SOCKET", "OUTLET",
        "PNL", "PANEL", "MCCB", "MCB", "ELB", "ACB", "BREAKER",
        "CABLE", "WIRE", "GND", "GROUND", "ELEC", "E-"
    )

    return any(k in name for k in elec_keywords)


def _bbox(e: dict) -> tuple[float, float, float, float] | None:
    b = e.get("bbox")
    if not isinstance(b, dict):
        return None

    try:
        if "x1" in b:
            return float(b["x1"]), float(b["y1"]), float(b["x2"]), float(b["y2"])
        if "min_x" in b:
            return float(b["min_x"]), float(b["min_y"]), float(b["max_x"]), float(b["max_y"])
    except (TypeError, ValueError, KeyError):
        return None

    return None


def _overlaps(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
    tol: float = 0.0,
) -> bool:
    ax1, ay1, ax2, ay2 = min(a[0], a[2]), min(a[1], a[3]), max(a[0], a[2]), max(a[1], a[3])
    bx1, by1, bx2, by2 = min(b[0], b[2]), min(b[1], b[3]), max(b[0], b[2]), max(b[1], b[3])

    return not (
        ax2 + tol < bx1
        or bx2 + tol < ax1
        or ay2 + tol < by1
        or by2 + tol < ay1
    )