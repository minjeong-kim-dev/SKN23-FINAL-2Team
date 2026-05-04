"""
File    : backend/services/agents/elec/sub/elec_attr_extractor.py
Description :
  텍스트 기반 전기 속성 추출 + 전기 설비 분류
"""

from __future__ import annotations

import logging
import re
from typing import Any

_log = logging.getLogger(__name__)

# ── 정규식 패턴 ─────────────────────────────────────────

_VOLTAGE_RE = re.compile(r"(?:AC|DC)?\s*(\d{2,4})\s*V", re.IGNORECASE)
_PHASE_RE   = re.compile(r"(\d)\s*[∅Φφ상]|단상", re.IGNORECASE)
_FREQ_RE    = re.compile(r"(\d{2})\s*HZ", re.IGNORECASE)
_SQ_RE      = re.compile(r"(\d+(?:\.\d+)?)\s*SQ", re.IGNORECASE)
_AMP_RE     = re.compile(r"(?<!V)(\d+(?:\.\d+)?)\s*A", re.IGNORECASE)

_GND_RE     = re.compile(r"\bGND\b|\bGROUND\b|\bEARTH\b|접지", re.IGNORECASE)
_MOTOR_RE   = re.compile(r"\bMOTOR\b|모터|모타", re.IGNORECASE)
_BREAKER_RE = re.compile(r"\bMCCB\b|\bMCB\b|\bELB\b|\bACB\b|차단기", re.IGNORECASE)


# ── 1. 텍스트 → 전기 속성 추출 ─────────────────────────

def extract_elec_attrs(text: str) -> dict[str, Any]:
    attrs: dict[str, Any] = {}

    vm = _VOLTAGE_RE.findall(text)
    if vm:
        attrs["voltage_v"] = int(vm[0])

    pm = _PHASE_RE.search(text)
    if pm:
        if "단상" in text:
            attrs["phase"] = 1
        else:
            attrs["phase"] = int(pm.group(1))

    fm = _FREQ_RE.search(text)
    if fm:
        attrs["frequency_hz"] = int(fm.group(1))

    sm = _SQ_RE.findall(text)
    if sm:
        attrs["cable_sqmm"] = float(sm[0])

    am = _AMP_RE.findall(text)
    if am:
        attrs["current_a"] = float(am[0])

    if _GND_RE.search(text):
        attrs["equip_type"] = "ground"
    elif _MOTOR_RE.search(text):
        attrs["equip_type"] = "motor"
    elif _BREAKER_RE.search(text):
        attrs["equip_type"] = "breaker"

    return attrs


# ── 2. BLOCK/레이어 기반 설비 분류 ───────────────────────

def classify_elec_entity(el: dict) -> dict[str, Any]:
    name = " ".join([
        str(el.get("effective_name") or ""),
        str(el.get("block_name") or ""),
        str(el.get("layer") or ""),
        str(el.get("type") or ""),
    ]).upper()

    result: dict[str, Any] = {}

    if "EXIT" in name and "LIGHT" in name:
        result["category"] = "LIGHT"
        result["subtype"] = "EXIT_LIGHT"

    elif "LIGHT" in name or "LAMP" in name:
        result["category"] = "LIGHT"

    elif "SWITCH" in name or re.search(r"\bSW\b", name):
        result["category"] = "SWITCH"

    elif "SOCKET" in name or "OUTLET" in name:
        result["category"] = "SOCKET"

    elif "PNL" in name or "PANEL" in name:
        result["category"] = "PANEL"

    elif any(k in name for k in ["MCCB", "MCB", "ELB", "ACB", "BREAKER"]):
        result["category"] = "BREAKER"

    elif "CABLE" in name or "WIRE" in name or "SQ" in name:
        result["category"] = "CABLE"

    if result:
        result["domain"] = "ELEC"

    return result


# ── 3. 속성 주입 + 분류 주입 ───────────────────────────

def inject_elec_data(
    elements: list[dict],
    object_mapping: list[dict],
) -> dict[str, dict]:
    """
    1. 텍스트 → 전기 속성 추출
    2. BLOCK → 전기 설비 분류
    """

    # ── 텍스트 → 블록 매핑 기반 속성 수집 ─────────────
    handle_labels: dict[str, list[str]] = {}

    for m in object_mapping:
        bh = str(m.get("block_handle", ""))
        label = str(m.get("label", "")).strip()
        if bh and label:
            handle_labels.setdefault(bh, []).append(label)

    handle_attrs: dict[str, dict] = {}

    for bh, labels in handle_labels.items():
        merged: dict[str, Any] = {}

        for label in labels:
            extracted = extract_elec_attrs(label)
            for k, v in extracted.items():
                if k not in merged:
                    merged[k] = v

        if merged:
            handle_attrs[bh] = merged

    # ── element에 주입 ─────────────────────────────
    injected_count = 0
    classified_count = 0

    for el in elements:
        handle = str(el.get("handle") or el.get("id") or "")

        # 1. 속성 주입
        attrs = handle_attrs.get(handle)
        if attrs:
            el.setdefault("elec_attrs", {}).update(attrs)
            injected_count += 1

        # 2. 설비 분류
        classified = classify_elec_entity(el)
        if classified:
            el.setdefault("elec_attrs", {}).update(classified)
            el.update(classified)
            classified_count += 1

    _log.info(
        "[ElecAttrExtractor] 속성주입=%d, 분류=%d",
        injected_count,
        classified_count,
    )

    return handle_attrs