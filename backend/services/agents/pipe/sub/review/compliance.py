"""
File    : backend/services/agents/piping/sub/review/compliance.py
Author  : 송주엽
Date    : 2026-04-14
Description : 배관 시방서 기반 설비 배치 정합성 검증 에이전트 (RAG 문서 + LLM 추론)

Modification History :
    - 2026-04-09 (송주엽) : 설비 정합성 파싱 결과와 컴플라이언스 기준 연동 작성
    - 2026-04-14 (송주엽) : OpenAI 클라이언트 제거, llm_service.generate_answer() 사용
    - 2026-04-15 (송주엽) : 파서 출력 필드명(id, diameter_mm, slope_pct 등)과 프롬프트 일치,
                            response_format=json_object 적용으로 파싱 안정성 개선
    - 2026-04-22 : check_compliance_parsed — elements 분할·다회 LLM 호출, violations 병합/중복 제거
    - 2026-04-23 : 다회 호출 — asyncio.gather + Semaphore(sLLM 동시 부하 제한)
    - 2026-04-23 : CAD_JSON_DEBUG 시 규정 LLM 응답 JSON 키·첫 위반 필드 키 로그
    - 2026-04-23 : 1회 호출 vs 청크 분기 — min(길이, cap)이 아닌 실제 len 으로 판단(대형 도면 오판 방지)
    - 2026-04-26 : LLM 토큰 초과(TPM) 방지를 위한 강력한 Whitelist 기반 데이터 경량화 적용
    - 2026-04-26 : 건축(A-/S-)·치수(DIM/DIMS/CEN 등) 레이어 엔티티 검증 대상 제외,
                  reference_rule 미제시 위반 후처리 제거
"""

import asyncio
import json
import logging

from backend.core.config import settings
from backend.services.agents.pipe.schemas import PipingViolationType
from backend.services import llm_service

# 128k 토큰 sLLM 한도 — 시스템 프롬프트 + 시방 RAG + 도면 JSON 합이 초과하지 않게 상한(문자)
_MAX_SPEC_CONTEXT_CHARS = 40_000
_MAX_LAYOUT_DATA_CHARS = 200_000
# 청크 검토: 청크당 elements JSON이 이 크기(문자)를 넘지 않게 분할 (시방+시스템과 합산 여유)
_MAX_LAYOUT_PER_CHUNK_CHARS = 50_000
# sLLM 동시에 너무 많이 때리지 않도록 (vLLM/런팟 OOM·큐 밀림 방지)
_MAX_COMPLIANCE_LLM_CONCURRENT = 4

# ── LLM 전송 전 element 경량화 (Whitelist 방식) ──────────────────────────────────
# TPM 한도 초과 방지를 위해 규정 검증에 꼭 필요한 속성만 허용합니다.
_ELEMENT_WHITELIST: frozenset[str] = frozenset({
    "handle", "id", "type", "layer", "name", "text",
    "diameter_mm", "pressure_mpa", "slope_pct", "material"
})

_ATTRS_COMPLIANCE_KEYS: frozenset[str] = frozenset({
    "tag_name", "size", "material", "flow", "pressure", "diameter", "pipe_type"
})

def _slim_element(el: dict) -> dict:
    """
    element dict에서 Whitelist에 있는 키만 남기고 모두 버립니다.
    특히 좌표(bbox, coordinates) 등 무거운 기하 데이터는 원천 차단됩니다.

    layer_role이 "arch" 또는 "aux"인 엔티티는 배관 규정 검증 대상이 아니므로 제거.
    layer_role이 "unknown"인 엔티티도 제거 — 레이어 역할이 불명확한 경우 오검출 방지.
    사용자별 레이어 역할 설정은 DB mapping_rules.layer_role 컬럼으로 구성하세요.
    """
    layer_role = str(el.get("layer_role") or "")
    # mep만 검증 대상 — arch/aux/unknown/미분류 모두 제외
    if layer_role and layer_role != "mep":
        return {}
    # layer_role 미설정(파싱 경로 차이 등) 시 fallback: 기존 동작 유지

    slim = {}
    for k, v in el.items():
        if k in _ELEMENT_WHITELIST:
            slim[k] = v

    # 의미 없는 단순 선형 객체(LINE)인데 텍스트/이름도 없으면 빈 딕셔너리 반환하여 제거
    ent_type = slim.get("type", "").upper()
    if ent_type in ["LINE", "LWPOLYLINE"] and not slim.get("text") and not slim.get("name"):
        return {}

    raw_attrs = el.get("properties") or el.get("attributes")
    if isinstance(raw_attrs, dict) and raw_attrs:
        kept = {k: v for k, v in raw_attrs.items() if k.lower() in _ATTRS_COMPLIANCE_KEYS}
        if kept:
            slim["properties"] = kept

    return slim


def _slim_parsed_for_llm(parsed: dict) -> dict:
    """
    check_compliance_parsed 진입 시 parsed 전체를 경량화.
    elements 목록만 slim하고 불필요한 기하 데이터 배열은 날립니다.
    """
    slimmed = dict(parsed)
    if "elements" in slimmed:
        filtered_elements = []
        for el in (slimmed["elements"] or []):
            if isinstance(el, dict):
                slim_el = _slim_element(el)
                if slim_el:  # 빈 객체가 아니면 추가
                    filtered_elements.append(slim_el)
        slimmed["elements"] = filtered_elements
        
    return slimmed

_VIOLATION_TYPES_STR = " | ".join(v.value for v in PipingViolationType)

_SYSTEM_PROMPT = f"""당신은 CAD-SLLM Agent 파이프라인의 '배관설비 규정 검증 서브 에이전트'입니다.
오직 RAG를 통해 제공된 [시방서 규정]만을 근거로 [현재 도면 데이터]의 정합성을 평가하십시오.
사전 학습된 외부 지식을 개입시켜서는 안 됩니다.

[절대 금지 사항]
1. `reference_rule`은 위에 제공된 [시방서 규정] 원문을 직접 인용해야 합니다.
   시방서에 명시된 조항이 없다면 위반으로 보고하지 마십시오. 빈 문자열·추상적 표현은 금지입니다.
2. `reason`은 반드시 `reference_rule`과 동일한 주제여야 합니다.
   reference_rule이 헤드 간격 규정이라면 reason도 헤드 간격에 관한 것이어야 하며,
   reference_rule이 가스계량기 이격에 관한 것이라면 reason도 그에 맞게 작성하십시오.
   서로 다른 규정·설비를 섞어 위반을 만들어서는 안 됩니다.
3. `required_value`의 수치 방향(이하/이상/미만/초과)은 `reference_rule`과 반드시 일치해야 합니다.
   reference_rule에 "2m 이하로 한다"가 있다면 required_value는 "2m 이하"여야 합니다.
   "이하" 규정을 "이상"으로, "이상" 규정을 "이하"로 반전시키는 것은 절대 금지입니다.
4. 아래 레이어 유형에 속하는 엔티티는 배관 규정 검증 대상이 아니므로 절대 위반으로 보고하지 마십시오:
   - 건축·구조 레이어: A-* / S-* 접두어, ARCH, WALL, COLUMN, SLAB, BEAM, STRUCTURE 등
   - 치수·주석 레이어: DIM, DIMS, DIMENSION, CEN, CENTER, ANNO, ANNOTATION, 치수 등
   - 보조·참조 레이어: DEFPOINTS, GRID, HATCH, XREF, VIEWPORT, TITLEBLOCK 등

[건축·구조 참조 (arch_elements, 선택)]
  JSON에 `arch_elements` 배열이 있으면, 이는 A-/S- 레이어(건축·구조) 또는
  긴 축방향 선분에서 추정한 proxy_wall 입니다.
  배관·설비(elements)의 위치가 벽/슬라브/기둥(건축)과의 이격, 관통, 층고 관계로 평가될 때
  `arch_elements`의 좌표·레이어를 활용하십시오. **위반 equipment_id는 반드시 elements(배관)의 id/handle**만
  사용하고, `arch_elements`는 근거 설명용으로만 인용하십시오.

[추가 공간 분석 필드]
  - pipe_topology   : pipe_runs(배관 경로 목록, handles·total_length·connected_blocks·material·diameter_mm)
                      equipment_graph(블록 간 연결). 배관 경로별 길이·연결 장비 확인에 활용하십시오.
  - mep_clearances  : MEP 블록 간 bbox 이격(separation_drawing). 설비 간 간격 규정 위반 판단에 활용.
  - wall_clearances : MEP 블록과 proxy_wall 간 이격(separation_drawing). 벽체 이격 규정 판단에 활용.
  ※ separation_drawing 단위는 도면 좌표 단위(통상 mm)입니다.

[도면 데이터 필드 설명]
각 설비(element)는 다음 필드를 가집니다:
  - id           : 설비 식별자 (TAG_NAME 또는 CAD handle)
  - handle       : 원본 CAD handle (위반 보고 시 반드시 이 값을 equipment_id로 사용)
  - type         : 설비 유형 (한국어 전문 용어, 예: "게이트밸브 50A", "펌프 #01")
  - layer        : CAD 레이어명
  - diameter_mm  : 관경 (mm, 0이면 도면에 명시 없음)
  - pressure_mpa : 설계 압력 (MPa, 0이면 도면에 명시 없음)
  - slope_pct    : 배관 기울기 (%, 0이면 도면에 명시 없음)
  - material     : 재질 (UNKNOWN이면 도면에 명시 없음 — layer명으로 추정 가능: L4=배관, GAS=가스배관)
  - properties   : BLOCK 속성 dict (SIZE, MATERIAL 등 포함 가능)

[검증 지침]
1. 규정 수치 추출: 시방서에서 이격 거리, 허용 압력, 최소 기울기, 행거 간격,
   구경 기준, 보온재 두께, 방화충전 요건, 내진 지지 기준 등을 파악합니다.
2. 상태 비교:
   a) 수치(diameter_mm, pressure_mpa, slope_pct) 비교: 값이 0이면 해당 수치 항목은 판단하지 마십시오.
   b) 위치·이격 규정: 공간 분석 필드(pipe_topology, clearances)를 참조하여 이격거리·설치위치 규정을 검토하십시오.
   c) 재질·종류 추정: material이 UNKNOWN이어도 layer명(L4·GAS 등)으로 배관 종류를 추정하여
      해당 규정을 적용하십시오.
   d) 설비 존재 규정: "특정 장치를 반드시 설치해야 한다"는 규정은 elements 목록에 해당 장치가
      있는지 확인하여 누락 여부를 보고하십시오.
3. 무결성 확인: 위반 사항이 없다면 반드시 빈 violations 배열만 반환합니다.

[출력 JSON 스키마]
반드시 아래 구조의 JSON 객체만 반환하고, 부가 설명은 절대 포함하지 마십시오.
{{
  "violations": [
    {{
      "equipment_id":   "도면 데이터의 id 필드 값 (TAG_NAME 또는 handle)",
      "violation_type": "{_VIOLATION_TYPES_STR} 중 정확히 하나",
      "reference_rule": "위반 근거 시방서 원문 (직접 인용)",
      "current_value":  "현재 도면 수치 (예: 0.6MPa, 3000mm)",
      "required_value": "규정 요구 수치 (예: 0.5MPa 이하, 2000mm 이하)",
      "reason":         "논리적 위반 사유 요약 (한국어)"
    }}
  ]
}}"""


def _is_direction_contradictory(v: dict) -> bool:
    """
    reference_rule의 기준 방향과 required_value가 모순인지 확인.
    예) reference_rule에 "이하로 한다"가 있는데 required_value에 "이상"이 있으면 모순.
    → LLM이 두 규정을 섞었을 가능성이 높음.
    """
    ref = (v.get("reference_rule") or "").lower()
    req = (v.get("required_value") or "").lower()
    if not ref or not req:
        return False
    if ("이하" in ref or "미만" in ref) and ("이상" in req or "초과" in req):
        return True
    if ("이상" in ref or "초과" in ref) and ("이하" in req or "미만" in req):
        return True
    return False


def _filter_valid_violations(violations: list) -> list:
    """
    LLM 응답 후처리.
    1. reference_rule 없는 위반 제거 (할루시네이션).
    2. reference_rule과 required_value 방향이 모순인 위반 제거 (규정 혼동).
    """
    _log = logging.getLogger(__name__)
    result = []
    n_no_ref = 0
    n_contradiction = 0
    for v in violations or []:
        if not isinstance(v, dict):
            continue
        ref = (v.get("reference_rule") or "").strip()
        if not ref:
            n_no_ref += 1
            _log.debug(
                "[ComplianceAgent] violation 제거(reference_rule 없음): equipment_id=%s violation_type=%s",
                v.get("equipment_id"), v.get("violation_type"),
            )
            continue
        if _is_direction_contradictory(v):
            n_contradiction += 1
            _log.info(
                "[ComplianceAgent] violation 제거(규정 방향 모순): equipment_id=%s "
                "ref=%r required=%r",
                v.get("equipment_id"),
                (v.get("reference_rule") or "")[:60],
                v.get("required_value"),
            )
            continue
        result.append(v)
    if n_no_ref or n_contradiction:
        _log.info(
            "[ComplianceAgent] 후처리 제거: reference_rule 미제시=%d, 방향 모순=%d",
            n_no_ref, n_contradiction,
        )
    return result


def _dedupe_violations(violations: list) -> list:
    """여러 청크에서 겹쳐 나온 동일 항목 제거.
    1차: (equipment_id, violation_type) 완전 일치 — 동일 설비·유형 중복 제거
    2차: 같은 키에서 reason이 가장 긴(상세한) 항목을 보존
    """
    best: dict[tuple, dict] = {}
    for v in violations or []:
        if not isinstance(v, dict):
            continue
        key = (
            str(v.get("equipment_id") or ""),
            str(v.get("violation_type") or ""),
        )
        existing = best.get(key)
        if existing is None or len(str(v.get("reason") or "")) > len(str(existing.get("reason") or "")):
            best[key] = v
    return list(best.values())


def _split_elements_by_json_size(elements: list) -> list[list]:
    """elements 를 JSON 직렬화 길이 기준으로 쪼갬(그리디, 최소 1개/청크)."""
    if not elements:
        return []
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
        """
        파싱 dict 전체에 대해 — 한 번에 컨텍스트 한도를 넘으면 elements 를 나눠
        check_compliance 를 여러 번 호출한 뒤 violations 를 합친다.
        """
        if not spec_context or not (spec_context or "").strip():
            return []
        elements = (parsed or {}).get("elements") or []
        if not elements:
            return []

        # ── LLM 전송 전 강력한 Whitelist 경량화 적용 ────
        slim = _slim_parsed_for_llm(parsed)
        slim_elements = slim.get("elements", [])
        layout_str = json.dumps(slim, ensure_ascii=False, default=str)
        orig_chars = len(json.dumps(parsed, ensure_ascii=False, default=str))
        logging.info(
            "[ComplianceAgent] 경량화 완료: %d → %d chars (%.0f%% 절감)",
            orig_chars, len(layout_str),
            (1 - len(layout_str) / max(orig_chars, 1)) * 100,
        )

        # 1회 호출: 잘림 없이(각각 cap 이하) + 합이 대략 모델 한도 안. — **실제** len 으로 판정.
        spec_n = len(spec_context or "")
        lay_n  = len(layout_str)
        if (
            lay_n <= _MAX_LAYOUT_DATA_CHARS
            and spec_n <= _MAX_SPEC_CONTEXT_CHARS
            and (lay_n + spec_n) < 250_000
        ):
            return await self.check_compliance(target_id, spec_context, layout_str)

        # 청크 분할도 slim된 elements 기준으로 수행
        parts = _split_elements_by_json_size(slim_elements)
        total = len(parts)
        if not parts:
            return []

        logging.info(
            "[ComplianceAgent] LLM 다중 청크 검토(병렬, 동시최대=%s): elements=%s → %s회, 레이아웃~%s자/청크",
            _MAX_COMPLIANCE_LLM_CONCURRENT,
            len(slim_elements),
            total,
            _MAX_LAYOUT_PER_CHUNK_CHARS,
        )
        sem = asyncio.Semaphore(_MAX_COMPLIANCE_LLM_CONCURRENT)

        async def _one(k: int, el_chunk: list) -> list:
            async with sem:
                sub: dict = {"elements": el_chunk}
                if k == 0 and isinstance(slim, dict):
                    ae = slim.get("arch_elements")
                    if isinstance(ae, list) and ae:
                        sub["arch_elements"] = ae
                    for key in (
                        "pipe_topology",
                        "mep_clearances",
                        "wall_clearances",
                    ):
                        if key in slim and slim.get(key) is not None:
                            sub[key] = slim[key]
                sub_str = json.dumps(sub, ensure_ascii=False, default=str)
                t_id = target_id
                info = (
                    f"\n(검토 구간: {k + 1}/{total} 청크 — 이 JSON elements 안의 설비만 평가. "
                    f"다른 구간은 별도 병렬 호출.)"
                )
                return await self.check_compliance(
                    t_id, spec_context, sub_str, extra_user_suffix=info
                )

        chunk_results = await asyncio.gather(
            *(_one(k, parts[k]) for k in range(total)),
            return_exceptions=True,
        )
        merged: list = []
        for k, r in enumerate(chunk_results):
            if isinstance(r, Exception):
                logging.error(
                    "[ComplianceAgent] chunk %s/%s LLM 실패(나머지 청크는 유지): %s",
                    k + 1,
                    total,
                    r,
                )
                continue
            if not isinstance(r, list):
                logging.warning(
                    "[ComplianceAgent] chunk %s/%s 비정상 응답 타입: %s",
                    k + 1,
                    total,
                    type(r),
                )
                continue
            merged.extend(r)
        return _dedupe_violations(merged)

    async def check_compliance(
        self, target_id: str, spec_context: str, layout_data: str, *, extra_user_suffix: str = ""
    ) -> list:
        """
        target_id   : 검토 대상 설비 ID (파서 출력의 id 필드값)
        spec_context: QueryAgent가 검색한 시방서 원문
        layout_data : ParserAgent 정규화 결과 JSON 문자열 {"elements": [...]}
        extra_user_suffix: 청크 힌트 등 LLM user 메시지 끝에 덧붙임

        반환: violations 리스트 (위반 없으면 [])
        """
        spec_in = (spec_context or "")[:_MAX_SPEC_CONTEXT_CHARS]
        if len(spec_context or "") > _MAX_SPEC_CONTEXT_CHARS:
            spec_in += "\n\n[... 시방서 본문이 길어 앞부분만 포함되었습니다.]"
            logging.warning(
                "[ComplianceAgent] spec_context truncated: %s → %s chars",
                len(spec_context or ""),
                _MAX_SPEC_CONTEXT_CHARS,
            )

        layout_in = (layout_data or "")[:_MAX_LAYOUT_DATA_CHARS]
        if len(layout_data or "") > _MAX_LAYOUT_DATA_CHARS:
            layout_in += "\n\n[... 도면 elements JSON이 컨텍스트 한도로 잘렸습니다. "
            "객체가 많은 도면은 부분 선택 검토·청크 검토로 나누는 것이 좋습니다.]"
            logging.warning(
                "[ComplianceAgent] layout_data truncated: %s → %s chars",
                len(layout_data or ""),
                _MAX_LAYOUT_DATA_CHARS,
            )

        target_info = (
            "도면 내 모든 배관 설비 (제공된 JSON elements 전체)"
            if (target_id or "") == "ALL"
            else f"특정 설비 (ID: {target_id})"
        )
        user_prompt = (
            f"[검토 대상]: {target_info}\n\n"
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
            viols = result.get("violations", [])
            if settings.CAD_JSON_DEBUG:
                v0 = viols[0] if viols and isinstance(viols[0], dict) else {}
                logging.getLogger(__name__).info(
                    "[ComplianceAgent] LLM json_object keys=%s n_violations=%s first_violation_keys=%s",
                    list(result.keys()),
                    len(viols) if isinstance(viols, list) else "n/a",
                    list(v0.keys()) if v0 else [],
                )
            return _filter_valid_violations(viols)
        if isinstance(result, str):
            if "sLLM" in result or "연결" in result:
                logging.warning(
                    "[ComplianceAgent] LLM 호출 실패/비JSON 응답, violations 생략: %s",
                    (result or "")[:200],
                )
                return []
            try:
                d = json.loads(result)
            except Exception:
                if settings.CAD_JSON_DEBUG:
                    logging.getLogger(__name__).info(
                        "[ComplianceAgent] json.loads fail raw_head=%r",
                        (result or "")[:400],
                    )
                return []
            if settings.CAD_JSON_DEBUG and isinstance(d, dict):
                viols2 = d.get("violations", [])
                v0 = viols2[0] if viols2 and isinstance(viols2[0], dict) else {}
                logging.getLogger(__name__).info(
                    "[ComplianceAgent] LLM str→json keys=%s n_violations=%s first_violation_keys=%s",
                    list(d.keys()),
                    len(viols2) if isinstance(viols2, list) else "n/a",
                    list(v0.keys()) if v0 else [],
                )
            return _filter_valid_violations(d.get("violations", [])) if isinstance(d, dict) else []
        if settings.CAD_JSON_DEBUG:
            logging.getLogger(__name__).info(
                "[ComplianceAgent] LLM result unexpected type=%s", type(result)
            )
        return []