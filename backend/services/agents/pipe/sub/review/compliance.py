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
    - 2026-04-29 (송주엽) : Phase 1 — confidence_score 자동 주입 (0.0~1.0)
                            Phase 4 — _is_piping_equipment(), _slim_element() 개선 (BLOCK 속성 선별 보존)
"""

import asyncio
import json
import logging
import re

from backend.core.config import settings
from backend.services.agents.pipe.schemas import PipingViolationType
from backend.services import llm_service

# 128k 토큰 sLLM 한도 — 시스템 프롬프트 + 시방 RAG + 도면 JSON 합이 초과하지 않게 상한(문자)
_MAX_SPEC_CONTEXT_CHARS = 100_000
_MAX_LAYOUT_DATA_CHARS = 1_000_000
# 청크 검토: 청크당 elements JSON이 이 크기(문자)를 넘지 않게 분할 (시방+시스템과 합산 여유)
_MAX_LAYOUT_PER_CHUNK_CHARS = 50_000
# sLLM 동시에 너무 많이 때리지 않도록 (vLLM/런팟 OOM·큐 밀림 방지)
_MAX_COMPLIANCE_LLM_CONCURRENT = 4

# ── LLM 전송 전 element 경량화 (Whitelist 방식) ──────────────────────────────────
# TPM 한도 초과 방지를 위해 규정 검증에 꼭 필요한 속성만 허용합니다.
_ELEMENT_WHITELIST: frozenset[str] = frozenset({
    # 기본 식별
    "handle", "id", "type", "layer", "name", "text",
    # 배관 핵심 속성
    "diameter_mm", "pressure_mpa", "slope_pct", "material",
    # 신규: 도면 표현 (도메인 판별·규정 매핑에 활용)
    "color",         # ACI 색상 → 도메인 추론
    "linetype",      # HIDDEN=숨김배관, DASHDOT=가스관 관례
    "angle_deg",     # 배관 방향 (기울기 규정)
    "rotation_deg",  # 밸브 설치 방향
    # 신규: 설계 데이터 (규정 비교에 직접 활용)
    "flow_rate_m3h", "temp_c", "velocity_ms",
    "hanger_spacing_mm",  # 행거 간격 명시값
    "elevation_mm",       # 배관 설치 높이
})

_ATTRS_COMPLIANCE_KEYS: frozenset[str] = frozenset({
    "tag_name", "size", "material", "flow", "pressure", "diameter", "pipe_type",
    "velocity", "temperature", "hanger_spacing",
})

# 치수·주석 레이어는 LLM 컨텍스트에서도 제외 (파서 필터를 혹시 통과한 경우 이중 방어)
_DIM_LAYER_COMPLIANCE_RE = re.compile(
    r"치수|^DIM|DIMS?$|^ANNO|ANNOTATION|^TXT[-_]|^TEXT[-_]",
    re.IGNORECASE,
)
# LLM 전송에서 제외할 raw_type (파서가 남긴 경우 대비)
_SKIP_TYPES_COMPLIANCE: frozenset[str] = frozenset({
    "DIMENSION", "HATCH", "VIEWPORT",
})


# 배관 설비 키워드 (BLOCK/INSERT 이름 판별)
_PIPING_BLOCK_KEYWORDS: frozenset[str] = frozenset({
    "VALVE", "PUMP", "TANK", "FILTER", "STRAINER", "TRAP", "CHECK",
    "GATE", "BALL", "GLOBE", "BUTTERFLY", "RELIEF", "REGULATOR",
    "METER", "GAUGE", "MANOMETER", "FLOW",
    # 한국어 약자
    "V", "P", "T", "F",
})


def _is_piping_equipment(el: dict) -> bool:
    """BLOCK/INSERT 엔티티가 배관 설비인지 판별한다.
    배관 속성(TAG_NAME·SIZE·MATERIAL 등)이 있거나 블록 이름이 배관 설비 키워드면 True.
    """
    raw_type = str(el.get("raw_type") or el.get("type") or "").upper()
    if raw_type not in ("BLOCK", "INSERT"):
        return False

    attrs = el.get("attributes") or {}
    if any(attrs.get(k) for k in ("TAG_NAME", "SIZE", "DIAMETER", "MATERIAL", "PRESSURE", "SLOPE")):
        return True
    if el.get("diameter_mm") or el.get("pressure_mpa"):
        return True

    name = str(el.get("name") or el.get("block_name") or "").upper()
    return any(kw in name for kw in _PIPING_BLOCK_KEYWORDS)


def _slim_element(el: dict) -> dict:
    """
    element dict에서 Whitelist에 있는 키만 남기고 모두 버립니다.
    특히 좌표(bbox, coordinates) 등 무거운 기하 데이터는 원천 차단됩니다.

    Phase 4 개선:
    - BLOCK/INSERT 중 배관 설비(_is_piping_equipment)이면 속성 전체 보존
    - 비배관 블록(범례·방위표 등)은 속성 제거
    """
    raw_type_upper = str(el.get("raw_type") or el.get("type") or "").upper()

    # 치수/해칭 타입 또는 치수 레이어 → 완전 제외
    if raw_type_upper in _SKIP_TYPES_COMPLIANCE:
        return {}
    layer_val = str(el.get("layer") or "")
    if layer_val and _DIM_LAYER_COMPLIANCE_RE.search(layer_val):
        return {}

    slim: dict = {}
    for k, v in el.items():
        if k in _ELEMENT_WHITELIST:
            slim[k] = v

    # 의미 없는 단순 선형 객체(LINE)는 제거
    ent_type = slim.get("type", "").upper()
    if ent_type in ("LINE", "LWPOLYLINE") and not slim.get("text") and not slim.get("name"):
        return {}

    # BLOCK/INSERT 속성 처리 (Phase 4)
    if raw_type_upper in ("BLOCK", "INSERT"):
        if _is_piping_equipment(el):
            # 배관 설비: 속성 전체 보존 (메타 누락 방지)
            slim["attributes"] = el.get("attributes") or {}
        else:
            # 비배관 블록(범례·방위표 등): 속성 제거
            slim.pop("attributes", None)
    else:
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

[건축·구조 참조 (arch_elements, 선택)]
  JSON에 `arch_elements` 배열이 있으면, 이는 A-/S- 레이어(건축·구조) 또는
  긴 축방향 선분에서 추정한 proxy_wall 입니다.
  배관·설비(elements)의 위치가 벽/슬라브/기둥(건축)과의 이격, 관통, 층고 관계로 평가될 때
  `arch_elements`의 좌표·레이어를 활용하십시오. **위반 equipment_id는 반드시 elements(배관)의 id/handle**만
  사용하고, `arch_elements`는 근거 설명용으로만 인용하십시오.

[추가 공간 분석 필드]
  - pipe_topology   : pipe_runs(배관 경로 목록, handles·total_length_mm·connected_blocks·material·diameter_mm)
                      equipment_graph(블록 간 연결). 배관 경로별 길이·연결 장비 확인에 활용하십시오.
  - mep_clearances  : MEP 블록 간 bbox 이격(separation_mm). 설비 간 간격 규정 위반 판단에 활용.
  - wall_clearances : MEP 블록과 proxy_wall 간 이격(separation_mm). 벽체 이격 규정 판단에 활용.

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

[신규 추출 필드 — 적극 활용 권장]
  - color             : AutoCAD 색상 인덱스(ACI). 4/154/170=배관(CYAN), 1/10=소방(RED), 8/9/250+=건축(GRAY)
  - linetype          : 선종류. CONTINUOUS=일반배관, HIDDEN=숨김(매립)배관, DASHDOT=가스관 관례
  - angle_deg         : LINE 배관 방향 각도 (0°=수평, 90°=수직). 기울기 규정 검토에 활용.
  - rotation_deg      : BLOCK(밸브·펌프) 설치 회전 방향. 설치 방향 규정 검토에 활용.
  - flow_rate_m3h     : 도면 주석에서 추출한 유량 (m³/h). 배관 구경 적정성 검토에 활용.
  - temp_c            : 도면 주석에서 추출한 유체 온도 (℃). 보온재·재질 규정 검토에 활용.
  - velocity_ms       : 도면 주석에서 추출한 유속 (m/s). 배관 유속 기준 초과 여부 판단에 활용.
  - hanger_spacing_mm : 도면 주석에서 추출한 행거 간격 명시값 (mm). 행거 간격 규정과 직접 비교.
  - elevation_mm      : 도면 주석에서 추출한 배관 설치 높이 FL/EL/GL 기준값 (mm).

[공간 분석 단위]
  - separation_mm      : 이격거리 mm 정규화값 (도면 단위 자동 환산). 규정 비교 시 이 값을 우선 사용하십시오.
  - separation_drawing : 원본 도면 좌표 단위 값 (참조용)

[배관 검증 10계명 - 환각 방지 절대 규칙]
위반하면 해당 violation 항목 또는 결과 전체가 폐기됩니다.

1. 설비 도메인 엄격 분리
   배관(L-*, GAS, P-*) 규정만 적용. 소방(SP-*, FP-*) 규정 교차 적용 절대 금지.
2. 속성 0값 처리
   diameter_mm=0, pressure_mpa=0, slope_pct=0 -> 도면에 명시 없음, 해당 항목 판정 제외.
3. 데이터 부재 = 위반 아님
   separation_mm / mep_clearances / wall_clearances가 공집합이면 이격거리 위반 보고 금지.
4. 규정 수치 단위 환산 의무
   규정 수치와 도면 수치를 동일 단위(mm)로 환산 후 비교. separation_mm 필드를 직접 사용.
5. 방향 논리 절대 준수
   reference_rule이 X 이하이면 required_value도 X 이하. 방향 반전 violation 포함 금지.
6. 있는 데이터 우선
   current_value 확인 불가 시 reason에 data_unavailable 기록 후 위반 제외.
7. 정상 상태 보고 금지
   위반 없으면 violations=[] 만 반환. 설명, 주의 문구 추가 금지.
8. 블록 속성 완전 신뢰
   BLOCK attributes에 없는 값은 상식으로 추론 금지. data_missing 코멘트 후 해당 규정 미적용.
9. 색상, 레이어 기반 도메인 확인
   CYAN 계열(color 4,154,170) 또는 L-*, GAS, P-* 레이어 -> 일반배관.
   GRAY 계열(color 8,9,250-255) 또는 A-* 레이어 -> 건축 선, 배관 규정 적용 금지.
10. 3D 측정 불가 한계 명시
    2D 평면도에는 높이, 깊이 없음 -> 3D 공간 규정(최소 설치 높이 등) 검증 금지.
    reason에 3d_data_unavailable 기록 후 violations 제외.


[레이어별 규정 도메인 강제 매핑 — 절대 규칙]
element의 layer 값을 먼저 확인하고, 해당 레이어가 속하는 설비 도메인에 맞는 규정만 적용하십시오.
도메인이 다른 규정을 교차 적용하면 결과 전체가 폐기됩니다.

  ① 일반 배관·가스 레이어 (L4, L3, GAS, P-* 등):
     → 배관 재질·관경·기울기·행거 간격·보온·내진 지지 등 일반 배관 규정만 적용.
     → 연소방지설비, 스프링클러, 소화헤드, 헤드 간격, 살수 관련 규정은 이 레이어에
        절대 적용하지 마십시오. 시방서에 해당 규정이 있더라도 무시하십시오.

  ② 소방·연소방지 레이어 (SP-, FIRE, 소방, 스프링클러 등):
     → 스프링클러, 연소방지설비, 소화배관 관련 규정만 적용.
     → 일반 가스배관(L4) 규정 혼용 금지.

  ③ 레이어 불명: 규정 적용 전 type 필드(설비 유형명)를 추가 확인하여 도메인을 판단하십시오.
     설비 유형이 불명확하면 해당 element는 위반 보고에서 제외하십시오.

[규정 적용 일관성 필수 준수]
각 위반 항목(violation)을 작성할 때 반드시 아래 규칙을 지키십시오. 위반하면 결과 자체가 폐기됩니다.
1. reference_rule과 equipment_id 설비 유형 일치: reference_rule에 인용한 규정의 설비 유형
   (예: 스프링클러 헤드, 배관, 밸브, 펌프 등)이 equipment_id에 해당하는 실제 설비 유형과
   반드시 일치해야 합니다. 소화헤드 규정을 가스계량기에 적용하는 것처럼 전혀 다른 설비에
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
      "reason":         "논리적 위반 사유 요약 (한국어)",
      "proposed_action": {{
        "type": "LAYER | CREATE_ENTITY | BLOCK_REPLACE (아래 규칙에 따라 하나 선택)",
        "new_layer":      "LAYER 타입 시: 올바른 레이어명 (예: P-PIPE, L4, GAS)",
        "new_block_name": "CREATE_ENTITY/BLOCK_REPLACE 타입 시: 삽입할 블록 정의명 (도면에 존재하는 블록만)",
        "base_x":         "CREATE_ENTITY 타입 시: 삽입 X 좌표 (도면 데이터에서 추출 가능한 경우만)",
        "base_y":         "CREATE_ENTITY 타입 시: 삽입 Y 좌표 (도면 데이터에서 추출 가능한 경우만)",
        "new_start":      {{"x": 0, "y": 0}},
        "new_end":        {{"x": 100, "y": 100}},
        "new_vertices":   [{{"x": 0, "y": 0, "bulge": 0}}]
      }}
    }}
  ]
}}

[proposed_action 사용 규칙]
- type = "LAYER"       : 설비가 잘못된 레이어에 있어 레이어명을 변경해야 할 때 사용.
                         new_layer에 올바른 레이어명(시방서·도면에서 확인 가능)을 기재하십시오.
- type = "CREATE_ENTITY": 규정상 필요한 배관/설비가 도면에 누락되어 새로 추가해야 할 때 사용.
                          new_block_name(도면 내 기존 블록명) 또는 기하 좌표를 함께 제공하십시오.
                          좌표를 알 수 없으면 이 타입을 사용하지 마십시오.
- type = "BLOCK_REPLACE": 삽입된 블록 심볼이 잘못되어 다른 블록으로 교체해야 할 때 사용.
                          new_block_name에 올바른 블록명을 기재하십시오.
- 불확실한 경우: proposed_action 필드 자체를 생략하십시오."""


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


# ── Phase 1: confidence_score 자동 계산 ──────────────────────────────────────
# violations에 confidence_score(0.0~1.0)와 confidence_reason을 추가한다.
# 점수는 측정값 존재 여부, 규정값 존재 여부, 재질 불명 등 신호를 종합한다.

_PIPE_LAYER_CONF_RE = re.compile(r"^L\d+$|^GAS|^P[-_]|배관", re.IGNORECASE)


def _compute_confidence_score(v: dict, handle_to_el: dict[str, dict]) -> tuple[float, str]:
    """단일 violation의 신뢰도 점수 계산 (0.0~1.0).

    감점 요소:
      -0.15  current_value 없음 (측정값 부재)
      -0.10  required_value 없음 (규정값 미확인)
      -0.10  material == UNKNOWN
      -0.05  레이어 역할 불명확
    가점 요소:
      +0.10  current_value & required_value 모두 있음 (실측 비교 가능)
    """
    score = 1.0
    reasons: list[str] = []

    eq_id = str(v.get("equipment_id") or "")
    el = handle_to_el.get(eq_id, {})

    cur = v.get("current_value")
    req = v.get("required_value")

    if not cur:
        score -= 0.15
        reasons.append("current_value_missing")
    if not req:
        score -= 0.10
        reasons.append("required_value_inferred")
    if cur and req:
        score += 0.10
        reasons.append("both_values_present")

    mat = str(el.get("material") or "").upper()
    if mat in ("UNKNOWN", ""):
        score -= 0.10
        reasons.append("material_unknown")

    layer = str(el.get("layer") or "")
    if layer and not _PIPE_LAYER_CONF_RE.search(layer) and not _FIRE_LAYER_RE.search(layer):
        score -= 0.05
        reasons.append("layer_role_unclear")

    return round(max(0.0, min(1.0, score)), 3), " | ".join(reasons) if reasons else "ok"


def _inject_confidence(violations: list, handle_to_el: dict[str, dict]) -> list:
    """violations 각 항목에 confidence_score, confidence_reason 필드를 추가한다."""
    out = []
    for v in violations or []:
        if not isinstance(v, dict):
            continue
        # 이미 점수가 있으면 재계산하지 않음
        if "confidence_score" not in v:
            sc, rsn = _compute_confidence_score(v, handle_to_el)
            v = dict(v)
            v["confidence_score"]  = sc
            v["confidence_reason"] = rsn
        out.append(v)
    return out


# ── LLM 출력 후처리: 내부 모순 위반 제거 ────────────────────────────────────────
# reference_rule과 required_value의 방향이 반대인 경우 LLM 환각으로 판단하여 제거한다.
# 예) reference_rule: "헤드 간격 2m 이하" + required_value: "2m 이상" → 모순 → 제거
_NUM_RE     = re.compile(r"(\d+(?:\.\d+)?)")
_UPPER_KORE = re.compile(r"이하|미만|이내|초과하지\s*않|넘지\s*않")   # ≤ 방향
_LOWER_KORE = re.compile(r"이상|초과(?!하지|되지)|이상이어야|이상으로")  # ≥ 방향


def _direction(text: str) -> str | None:
    """텍스트에서 방향 키워드를 검출한다. 'upper'(≤) / 'lower'(≥) / None"""
    if _UPPER_KORE.search(text):
        return "upper"
    if _LOWER_KORE.search(text):
        return "lower"
    return None


def _validate_violations(violations: list) -> list:
    """LLM이 생성한 violations에서 내부 모순 항목을 제거한다.

    모순 조건:
    - reference_rule과 required_value에서 동일한 수치가 등장하고,
    - 두 텍스트의 방향(이하/이상)이 서로 반대인 경우.
    방향이 명확하지 않거나 수치가 없으면 제거하지 않는다(보수적 처리).
    """
    clean: list = []
    for v in violations or []:
        if not isinstance(v, dict):
            continue
        ref   = str(v.get("reference_rule") or "")
        reqv  = str(v.get("required_value")  or "")

        ref_dir  = _direction(ref)
        reqv_dir = _direction(reqv)

        if ref_dir and reqv_dir and ref_dir != reqv_dir:
            # 수치까지 겹치는지 확인 (수치가 다르면 다른 규정일 수 있음)
            ref_nums  = set(_NUM_RE.findall(ref))
            reqv_nums = set(_NUM_RE.findall(reqv))
            if ref_nums & reqv_nums:          # 공통 수치가 있으면서 방향이 반대 → 모순
                logging.warning(
                    "[ComplianceAgent] 모순 위반 제거 — equipment_id=%s "
                    "ref_dir=%s reqv_dir=%s nums=%s ref=%r reqv=%r",
                    v.get("equipment_id"),
                    ref_dir, reqv_dir,
                    ref_nums & reqv_nums,
                    ref[:80], reqv[:80],
                )
                continue

        clean.append(v)
    return clean


# ── LLM 출력 후처리: 레이어-도메인 불일치 위반 제거 ──────────────────────────────
# reference_rule이 소방(연소방지/스프링클러) 도메인인데 element 레이어가 일반 배관(L4 등)이면 환각.
# 반대로 reference_rule이 가스 도메인인데 소방 레이어에 적용되는 경우도 제거.
_FIRE_RULE_RE = re.compile(
    r"연소방지설비|스프링클러\s*헤드|소화\s*헤드|헤드와\s*헤드\s*사이|살수\s*헤드|"
    r"헤드\s*설치\s*시|헤드\s*간격|헤드\s*사이의\s*이격",
    re.IGNORECASE,
)
_FIRE_LAYER_RE = re.compile(
    r"SP[-_]|^FIRE|소방|스프링클러|연소방지|SPKL|SPRINK|^FP[-_]|^SP\d",
    re.IGNORECASE,
)
# 일반 배관·가스 레이어 패턴 (L4, L3, GAS, P-, 배관 등)
_PIPE_LAYER_RE = re.compile(
    r"^L\d+$|^GAS|^P[-_]|배관",
    re.IGNORECASE,
)


def _filter_domain_mismatch(violations: list, handle_to_layer: dict[str, str]) -> list:
    """reference_rule 도메인과 element 레이어 도메인이 불일치하는 환각 위반을 제거한다.

    대표 패턴:
    - 소방/연소방지설비 규정 → L4(일반배관) 레이어 설비에 적용 → 제거
    """
    clean: list = []
    for v in violations or []:
        if not isinstance(v, dict):
            clean.append(v)
            continue

        ref   = str(v.get("reference_rule") or "")
        eq_id = str(v.get("equipment_id") or "")
        layer = handle_to_layer.get(eq_id, "")

        # 소방 규정인데 소방 레이어가 아닌 경우 (예: L4, GAS 등)
        if _FIRE_RULE_RE.search(ref):
            if layer and not _FIRE_LAYER_RE.search(layer):
                logging.warning(
                    "[ComplianceAgent] 도메인 불일치 제거(소방규정→비소방레이어) "
                    "equipment_id=%s layer=%r ref=%r",
                    eq_id, layer, ref[:100],
                )
                continue

        clean.append(v)
    return clean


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

        # ── 원본 parsed에서 handle/id → layer 맵 + element 맵 구성 ────────────
        _handle_to_layer: dict[str, str] = {}
        _handle_to_el: dict[str, dict] = {}
        for _el in elements:
            if isinstance(_el, dict):
                _h = str(_el.get("handle") or _el.get("id") or "")
                if _h:
                    _handle_to_layer[_h] = str(_el.get("layer") or "")
                    _handle_to_el[_h] = _el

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
            and (lay_n + spec_n) < 100_000
        ):
            result = await self.check_compliance(target_id, spec_context, layout_str)
            result = _validate_violations(result)
            result = _filter_domain_mismatch(result, _handle_to_layer)
            return _inject_confidence(result, _handle_to_el)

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
        deduped = _dedupe_violations(merged)
        validated = _validate_violations(deduped)
        filtered = _filter_domain_mismatch(validated, _handle_to_layer)
        return _inject_confidence(filtered, _handle_to_el)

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
            return viols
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
            return d.get("violations", []) if isinstance(d, dict) else []
        if settings.CAD_JSON_DEBUG:
            logging.getLogger(__name__).info(
                "[ComplianceAgent] LLM result unexpected type=%s", type(result)
            )
        return []
