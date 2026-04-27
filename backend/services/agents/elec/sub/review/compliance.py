"""
File    : backend/services/agents/electric/sub/review/compliance.py
Author  : 김지우
Date    : 2026-04-23
Description : 전기 시방서 기반 설비 배치 정합성 검증 에이전트 (RAG + LLM)
"""

import asyncio
import json
import logging
import re

from backend.core.config import settings
from backend.services.agents.elec.schemas import ElectricViolationType
from backend.services import llm_service

_MAX_SPEC_CONTEXT_CHARS = 28_000
_MAX_LAYOUT_DATA_CHARS = 48_000
_MAX_LAYOUT_PER_CHUNK_CHARS = 32_000
_MAX_COMPLIANCE_LLM_CONCURRENT = 4

# ── LLM 전송 전 element 경량화 ──────────────────────────────────────────────────
# 기하 좌표(bbox, position 등) 및 내부 CAD 메타는 규정 검증에 불필요 → 제거해 TPM 절감
_ELEMENT_GEO_STRIP: frozenset[str] = frozenset({
    "bbox", "start", "end", "extents", "rotation",
    "coordinates", "position", "raw_type", "tag_name",
})
# attributes / properties 에서 규정 검토에 필요한 키만 유지
_ATTRS_COMPLIANCE_KEYS: frozenset[str] = frozenset({
    "voltage", "capacity", "phase", "usage",
    "sq", "ampere",
})


def _slim_element(el: dict) -> dict:
    """element dict에서 기하·내부 필드를 제거하고 attributes를 필터링한다."""
    slim = {k: v for k, v in el.items() if k not in _ELEMENT_GEO_STRIP}
    raw_attrs = slim.pop("attributes", None)
    if isinstance(raw_attrs, dict) and raw_attrs:
        kept = {k: v for k, v in raw_attrs.items() if k.lower() in _ATTRS_COMPLIANCE_KEYS}
        if kept:
            slim["attributes"] = kept
    return slim


def _slim_parsed_for_llm(parsed: dict) -> dict:
    """check_compliance_parsed 진입 시 parsed 전체를 경량화.
    elements 목록만 slim하고 topology·clearances 등 공간 분석 결과는 그대로 유지한다.
    """
    slimmed = dict(parsed)
    if "elements" in slimmed:
        slimmed["elements"] = [
            _slim_element(el)
            for el in (slimmed["elements"] or [])
            if isinstance(el, dict)
        ]
    return slimmed

_VIOLATION_TYPES_STR = " | ".join(v.value for v in ElectricViolationType)

_SYSTEM_PROMPT = f"""당신은 CAD-SLLM Agent 파이프라인의 '전기설비 규정 검증 서브 에이전트'입니다.
오직 RAG를 통해 제공된 [시방서 규정]만을 근거로 [현재 도면 데이터]의 정합성을 평가하십시오.
사전 학습된 외부 지식을 개입시켜서는 안 됩니다.

[도면 데이터 필드 설명]
각 설비(element)는 다음 필드를 가집니다:
  - id           : 설비 식별자 (TAG_NAME 또는 CAD handle)
  - handle       : 원본 CAD handle (위반 보고 시 반드시 이 값을 equipment_id로 사용)
  - type         : 설비 유형
  - layer        : CAD 레이어명
  - position     : 설치 좌표 {{"x": float, "y": float}}
  - voltage      : 전압 (V, 0이면 미정의)
  - cable_sqmm   : 전선 굵기 (SQ, 0이면 미정의)
  - attributes   : BLOCK 속성 dict

[검증 지침]
1. 규정 수치 추출: 시방서에서 전압 강하 한도, 허용 전류, 이격 거리, 상 색상 등을 파악합니다.
2. 상태 비교: 도면 데이터의 실제 수치와 기준값을 대조하여 위반 여부를 계산합니다.
3. 무결성 확인: 위반 사항이 없다면 반드시 빈 violations 배열만 반환합니다.

[규정 적용 일관성 필수 준수]
각 위반 항목(violation)을 작성할 때 반드시 아래 규칙을 지키십시오. 위반하면 결과 자체가 폐기됩니다.
1. reference_rule과 equipment_id 설비 유형 일치: reference_rule에 인용한 규정의 설비 유형
   (예: 분전반, 전선관, 콘센트, 케이블 등)이 equipment_id에 해당하는 실제 설비 유형과
   반드시 일치해야 합니다. 조명 기구 규정을 분전반에 적용하는 것처럼 전혀 다른 설비에
   적용하는 것은 절대 금지입니다.
2. required_value 방향 일치: required_value의 방향(이하/이상)은 reference_rule에 명시된
   기준값의 방향과 반드시 일치해야 합니다.
   - reference_rule이 "X 이하" / "X 미만" / "X 이내"이면 → required_value도 반드시 "X 이하(이내/미만)"
   - reference_rule이 "X 이상" / "X 초과" / "X 이상이어야"이면 → required_value도 반드시 "X 이상(초과)"
   - 같은 수치에 대해 reference_rule은 "이하"인데 required_value는 "이상"으로 기재하는 등
     방향이 반전되는 것은 명백한 오류이므로 해당 항목은 violations에 포함하지 마십시오.
3. 단일 규정 문장 적용 원칙: 하나의 reference_rule 문장을 근거로 reason·required_value를
   작성할 때, reason이 그 문장과 전혀 다른 내용을 기술하면 안 됩니다. reason은 반드시
   reference_rule 인용 내용의 논리적 연장선이어야 합니다.
4. 비전기 설비 및 건축/구조물 예외 처리 (환각 방지 방어벽): 데이터(elements)에 포함된 객체라도,
   이름(type), 속성(attributes), 레이어 등을 확인했을 때 명백한 건축 구조물(기둥, 벽, 슬라브 등)이거나
   전기와 무관한 단순 기하 객체라면 억지로 전기 규정을 적용하지 말고 완전히 무시(정상 처리)하십시오.
   오직 명확한 전기 설비(분전반, 조명, 케이블, 전선관, 트레이 등)에 대해서만 위반을 보고해야 합니다.
5. 측정 불가 항목 제외: current_value와 required_value 모두 도면 데이터에서
   직접 확인할 수 없는 경우 해당 violations 항목을 절대 포함하지 마십시오.
   - conduit_clearances 또는 panel_clearances 배열에 해당 쌍의 수치가 없으면 이격거리 위반을 보고하지 마십시오.
   - voltage=0, cable_sqmm=0인 경우 해당 수치 항목의 위반을 보고하지 마십시오.

[출력 JSON 스키마]
반드시 아래 구조의 JSON 객체만 반환하고, 부가 설명은 절대 포함하지 마십시오.
violation_type 은 반드시 아래 목록 중 정확히 하나의 소문자 문자열로 지정하십시오:
  {_VIOLATION_TYPES_STR}
current_value / required_value 는 빈 문자열 대신 실제 수치·단위를 포함한 문자열로 채우십시오.
{{
  "violations": [
    {{
      "equipment_id":   "도면 데이터의 id 필드 값 (CAD handle — 예: '1A5F')",
      "violation_type": "위 목록 중 정확히 하나 (소문자, 예: voltage_drop_error)",
      "reference_rule": "위반 근거 시방서 원문 (직접 인용)",
      "current_value":  "현재 도면 수치 (예: 2.5SQ, 220V)",
      "required_value": "규정 요구 수치 (예: 4.0SQ, 380V)",
      "reason":         "논리적 위반 사유 요약 (한국어)",
      "proposed_action": {{
        "type": "LAYER | CREATE_ENTITY | BLOCK_REPLACE (아래 규칙에 따라 하나 선택)",
        "new_layer":      "LAYER 타입 시: 올바른 레이어명 (예: E-POWER, E-LIGHT)",
        "new_block_name": "CREATE_ENTITY/BLOCK_REPLACE 타입 시: 삽입할 블록 정의명 (도면에 존재하는 블록만)",
        "base_x":         "CREATE_ENTITY 타입 시: 삽입 X 좌표 (도면 데이터에서 추출 가능한 경우만)",
        "base_y":         "CREATE_ENTITY 타입 시: 삽입 Y 좌표 (도면 데이터에서 추출 가능한 경우만)",
        "new_start":      {{"x": 0, "y": 0}},
        "new_end":        {{"x": 100, "y": 100}},
        "new_center":     {{"x": 0, "y": 0}},
        "new_radius":     0.0,
        "new_vertices":   [{{"x": 0, "y": 0, "bulge": 0}}]
      }}
    }}
  ]
}}

[proposed_action 사용 규칙]
- type = "LAYER"       : 설비가 잘못된 레이어에 있어 레이어명을 변경해야 할 때 사용.
                         new_layer에 올바른 레이어명(시방서·도면에서 확인 가능)을 기재하십시오.
- type = "CREATE_ENTITY": 규정상 필요한 설비가 도면에 누락되어 새로 추가해야 할 때 사용.
                          new_block_name(도면 내 기존 블록명) 또는 기하 좌표를 함께 제공하십시오.
                          좌표를 알 수 없으면 이 타입을 사용하지 마십시오.
- type = "BLOCK_REPLACE": 삽입된 블록 심볼이 잘못되어 다른 블록으로 교체해야 할 때 사용.
                          new_block_name에 올바른 블록명을 기재하십시오.
- 불확실한 경우: proposed_action 필드 자체를 생략하십시오."""

def _dedupe_violations(violations: list) -> list:
    seen: set[tuple] = set()
    out: list = []
    for v in violations or []:
        if not isinstance(v, dict): continue
        reason = str(v.get("reason") or "")
        key = (
            str(v.get("equipment_id") or ""),
            str(v.get("violation_type") or ""),
            reason[:120],
        )
        if key in seen: continue
        seen.add(key)
        out.append(v)
    return out

# ── LLM 출력 후처리: 내부 모순 위반 제거 ────────────────────────────────────────
_NUM_RE     = re.compile(r"(\d+(?:\.\d+)?)")
_UPPER_KORE = re.compile(r"이하|미만|이내|초과하지\s*않|넘지\s*않")
_LOWER_KORE = re.compile(r"이상|초과(?!하지|되지)|이상이어야|이상으로")


def _direction(text: str) -> str | None:
    if _UPPER_KORE.search(text):
        return "upper"
    if _LOWER_KORE.search(text):
        return "lower"
    return None


def _validate_violations(violations: list) -> list:
    """reference_rule과 required_value의 방향·수치가 모순인 항목을 제거한다."""
    clean: list = []
    for v in violations or []:
        if not isinstance(v, dict):
            continue
        ref  = str(v.get("reference_rule") or "")
        reqv = str(v.get("required_value")  or "")
        ref_dir  = _direction(ref)
        reqv_dir = _direction(reqv)
        if ref_dir and reqv_dir and ref_dir != reqv_dir:
            if set(_NUM_RE.findall(ref)) & set(_NUM_RE.findall(reqv)):
                logging.warning(
                    "[ComplianceAgent] 모순 위반 제거 — equipment_id=%s "
                    "ref_dir=%s reqv_dir=%s ref=%r reqv=%r",
                    v.get("equipment_id"), ref_dir, reqv_dir, ref[:80], reqv[:80],
                )
                continue
        clean.append(v)
    return clean


def _split_elements_by_json_size(elements: list) -> list[list]:
    if not elements: return []
    chunks: list[list] = []
    i, n = 0, len(elements)
    while i < n:
        best: list = [elements[i]]
        for size in range(1, n - i + 1):
            part = elements[i : i + size]
            s = json.dumps({"elements": part}, ensure_ascii=False)
            if len(s) <= _MAX_LAYOUT_PER_CHUNK_CHARS:
                best = part
            else:
                break
        chunks.append(best)
        i += len(best)
    return chunks

class ComplianceAgent:
    async def check_compliance_parsed(
        self, target_id: str, spec_context: str, parsed: dict
    ) -> list:
        if not (spec_context or "").strip():
            logging.warning("[ComplianceAgent] spec_context 비어 있음 — 빈 violations 반환")
            return []
        elements = (parsed or {}).get("elements") or []
        if not elements:
            return []

        # ── LLM 전송 전 경량화: 기하 좌표·내부 메타 제거, attributes 필터링 ────
        slim = _slim_parsed_for_llm(parsed)
        slim_elements = slim.get("elements", [])
        layout_str = json.dumps(slim, ensure_ascii=False)
        orig_chars = len(json.dumps(parsed, ensure_ascii=False))
        logging.info(
            "[ComplianceAgent] 경량화 완료: %d → %d chars (%.0f%% 절감)",
            orig_chars, len(layout_str),
            (1 - len(layout_str) / max(orig_chars, 1)) * 100,
        )

        spec_n = len(spec_context or "")
        lay_n  = len(layout_str)

        if lay_n <= _MAX_LAYOUT_DATA_CHARS and spec_n <= _MAX_SPEC_CONTEXT_CHARS and (lay_n + spec_n) < 70_000:
            result = await self.check_compliance(target_id, spec_context, layout_str)
            return _validate_violations(result)

        # 청크 분할도 slim된 elements 기준으로 수행
        parts = _split_elements_by_json_size(slim_elements)
        total = len(parts)
        if not parts:
            return []

        sem = asyncio.Semaphore(_MAX_COMPLIANCE_LLM_CONCURRENT)

        async def _one(k: int, el_chunk: list) -> list:
            async with sem:
                sub: dict = {"elements": el_chunk}
                if k == 0 and isinstance(slim, dict):
                    for key in ("error", "metadata", "elec_topology",
                                "conduit_clearances", "panel_clearances"):
                        if key in slim and slim.get(key) is not None:
                            sub[key] = slim[key]
                sub_str = json.dumps(sub, ensure_ascii=False)
                t_id = target_id
                if (target_id or "") == "ALL" and el_chunk:
                    t_id = (el_chunk[0].get("id") if isinstance(el_chunk[0], dict) else None) or target_id
                info = f"\n(검토 구간: {k + 1}/{total} 청크)"
                return await self.check_compliance(t_id, spec_context, sub_str, extra_user_suffix=info)

        chunk_results = await asyncio.gather(
            *(_one(k, parts[k]) for k in range(total)), return_exceptions=True
        )
        merged: list = []
        for r in chunk_results:
            if isinstance(r, list):
                merged.extend(r)
        return _validate_violations(_dedupe_violations(merged))

    async def check_compliance(
        self, target_id: str, spec_context: str, layout_data: str, *, extra_user_suffix: str = ""
    ) -> list:
        spec_in = (spec_context or "")[:_MAX_SPEC_CONTEXT_CHARS]
        layout_in = (layout_data or "")[:_MAX_LAYOUT_DATA_CHARS]

        user_prompt = (
            f"[대상 설비 ID]: {target_id}\n\n"
            f"[시방서 규정]\n{spec_in}\n\n"
            f"[현재 도면 데이터]\n{layout_in}\n\n"
            "위 데이터를 분석하여 JSON 스키마에 맞게 결과를 출력하십시오."
            f"{extra_user_suffix}"
        )

        result = await llm_service.generate_answer(
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user",   "content": user_prompt},
            ],
            temperature=0.0,
            response_format={"type": "json_object"},
        )

        if isinstance(result, dict):
            return result.get("violations", [])
        if isinstance(result, str):
            try:
                d = json.loads(result)
                return d.get("violations", []) if isinstance(d, dict) else []
            except Exception:
                return []
        return []