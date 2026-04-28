"""
File    : backend/services/agents/piping/sub/review/parser.py
Author  : 송주엽
Create  : 2026-04-09
Description : C# 클라이언트가 전송한 도면 JSON을 정규화하여
              ComplianceAgent가 소비할 수 있는 구조체로 변환합니다.

Modification History :
    - 2026-04-09 (송주엽) : 도면 JSON 정규화 파서 로직 작성
    - 2026-04-15 (송주엽) : C# 엔티티 형식(handle/bbox/center/insert_point) 완전 지원,
                            "entities"·"elements" 키 모두 허용,
                            diameter·position 다중 소스 파생,
                            equipment_id = TAG_NAME 우선 → handle 폴백
    - 2026-04-16 (송주엽) : 공통 다중객체 매핑 모듈(common.multi_object_mapper) 연동.
                            map_texts_to_blocks() / async_map_texts_to_blocks() 메서드 추가.
                            배관 도메인 LayerBonusConfig(L4/TEX) 적용.
    - 2026-04-23 : CAD_JSON_DEBUG 시 최상위 키·요소 샘plers(handle/type/attributes 키) INFO 로그
"""

import json
import logging
import re
from typing import Any

from backend.core.config import settings

from backend.services.agents.common.multi_object_mapper import (
    MappingResult,
    find_best_match,
)
from backend.services.agents.common.object_mapping_utils import (
    map_texts_to_blocks as _map_texts_to_blocks_util,
    PIPE_LAYER_BONUS,
)

_PIPING_LAYER_BONUS = PIPE_LAYER_BONUS

# ── 배관 규정 검증과 무관한 엔티티 타입 / 레이어 / 블록명 제외 ────────────────────
# ① CAD 엔티티 타입 기준: DIMENSION, HATCH 등은 도면 주석이므로 배관 설비 아님
_SKIP_RAW_TYPES: frozenset[str] = frozenset({
    "DIMENSION", "HATCH", "VIEWPORT", "OLE2FRAME",
})

# ② 레이어 이름 기준: 치수·주석 전용 레이어 (레이어 이름이 "치수", "DIM" 등일 때)
#    ※ 같은 레이어에 치수/설비가 혼재하는 도면에서는 효과 없음 → ③④ 보완
_DIM_LAYER_RE = re.compile(
    r"치수|^DIM|DIMS?$|^ANNO|ANNOTATION|^TXT[-_]|^TEXT[-_]",
    re.IGNORECASE,
)

# ③ 블록 이름 기준: 치수 기호 블록, 화살표, 중심마크 등 비설비 블록
#    AutoCAD 표준 치수 심볼·사용자 치수 마크 블록 이름 패턴
_DIM_BLOCK_NAME_RE = re.compile(
    r"치수|DIMTICK|DIM[-_]|^TICK|^CROSS|^ARROW|^CENTER[-_]MARK|"
    r"^_OPEN|^_CLOSED|^_OBLIQUE|^_DOTSMALL|^_DOT|^_INTEGRAL|"
    r"^_ARCH|^_SMALL|ACAD_DIMSTYLE",
    re.IGNORECASE,
)


class ParserAgent:
    """
    C# → Python 방향으로 전달되는 도면 JSON을 ComplianceAgent 입력 형식으로 정규화합니다.

    C# 엔티티 공통 필드: handle, type, layer, bbox, color, linetype, lineweight
    타입별 추가 필드:
      LINE     : start, end, length, angle
      CIRCLE   : center, radius, diameter
      ARC      : center, radius, start_angle, end_angle
      POLYLINE : vertices[], is_closed, perimeter, area
      BLOCK    : block_name, insert_point, rotation, scale_x/y/z, attributes{}
      MTEXT    : text, insert_point, text_height
      TEXT     : text, insert_point, text_height
      DIMENSION: measurement, dim_type, xline1_point, xline2_point
      HATCH    : pattern_name, hatch_area, boundary_count
      SOLID    : corner1..4
      MLEADER  : text, start, end
      SPLINE   : fit_points[], is_closed
      ELLIPSE  : center, major_axis, minor_ratio
    """

    # C# 엔티티 최소 필수 필드 (handle + type 만 요구)
    _REQUIRED = {"handle", "type"}

    def _item_to_parsed_element(
        self,
        item: Any,
        term_map: dict[str, str],
        entity_type_map: dict[str, str],
    ) -> dict | None:
        if not isinstance(item, dict) or not self._REQUIRED.issubset(item.keys()):
            return None
        handle = str(item["handle"])
        raw_type = str(item["type"])
        layer = str(item.get("layer", ""))

        # ① 엔티티 타입 기준 제외: DIMENSION, HATCH 등
        if raw_type.upper() in _SKIP_RAW_TYPES:
            return None
        # ② 치수/주석 전용 레이어 제외 (레이어명이 명확할 때만 — 빈 레이어는 통과)
        if layer and _DIM_LAYER_RE.search(layer):
            return None

        attrs = item.get("attributes") or {}
        equipment_id = str(attrs.get("TAG_NAME") or handle)
        block_name = str(item.get("block_name") or "")

        # ③ 블록 이름 기준 제외: 치수 기호·화살표·중심마크 등 비설비 블록
        if block_name and _DIM_BLOCK_NAME_RE.search(block_name):
            return None

        # ④ 데이터 내용 기준 제외: 같은 레이어에 설비·치수가 혼재하는 도면 대응
        #    BLOCK/INSERT 인데 배관 속성이 전혀 없고, MappingAgent term_map에도 없으면
        #    도면 심볼(치수기준점, 방위표, 범례기호 등)으로 판단하여 제외한다.
        #
        #    ※ 이 판정은 term_map이 로드된 이후에만 신뢰할 수 있다.
        #      term_map이 비어 있으면 block_name 자체가 없는 경우만 제외(보수적).
        if raw_type.upper() in {"BLOCK", "INSERT", "POINT"}:
            has_pipe_attr = bool(
                attrs.get("TAG_NAME")
                or attrs.get("SIZE")
                or attrs.get("DIAMETER")
                or attrs.get("MATERIAL")
                or attrs.get("PRESSURE")
                or attrs.get("SLOPE")
                or item.get("diameter")
                or item.get("pressure")
            )
            if not has_pipe_attr:
                # term_map이 채워진 경우: 블록 이름이 매핑 테이블에 있어야 설비로 인정
                if term_map:
                    if not term_map.get(block_name):
                        return None   # 알 수 없는 블록 + 배관 속성 없음 → 심볼
                else:
                    # term_map 없음(매핑 미완): 블록 이름 자체가 없을 때만 제외(보수적)
                    if not block_name:
                        return None
        resolved_type = (
            term_map.get(block_name)
            or term_map.get(layer)
            or entity_type_map.get(raw_type.upper())
            or raw_type
        )
        position = (
            item.get("center")
            or item.get("insert_point")
            or item.get("start")
            or self._bbox_center(item.get("bbox"))
            or {"x": 0.0, "y": 0.0}
        )
        diameter_mm = (
            self._to_float(item.get("diameter"))
            or self._to_float(item.get("radius", 0)) * 2
            or self._parse_dn_size(attrs.get("SIZE", ""))
        )
        pressure_mpa = self._to_float(attrs.get("PRESSURE") or item.get("pressure", 0))
        slope_pct = self._to_float(attrs.get("SLOPE") or item.get("slope", 0))
        material = str(
            item.get("material")
            or attrs.get("MATERIAL")
            or attrs.get("MAT")
            or "UNKNOWN"
        )
        out_el: dict[str, Any] = {
            "id": equipment_id,
            "handle": handle,
            "type": resolved_type,
            "raw_type": raw_type,
            "layer": layer,
            "position": position,
            "diameter_mm": diameter_mm,
            "pressure_mpa": pressure_mpa,
            "slope_pct": slope_pct,
            "material": material,
            "attributes": attrs,
        }
        # LINE/ARC 타입은 끝점(start, end)을 보존 — 파이프 위상 분석(단선 감지)에 필수
        if raw_type.upper() in ("LINE", "ARC", "POLYLINE", "LWPOLYLINE"):
            if item.get("start"):
                out_el["start"] = item["start"]
            if item.get("end"):
                out_el["end"] = item["end"]
            if item.get("length") is not None:
                out_el["length"] = item["length"]
            if item.get("vertices"):
                out_el["vertices"] = item["vertices"]

        lr = item.get("layer_role")
        if lr is not None:
            out_el["layer_role"] = lr
        return out_el

    def parse(self, layout_data: str | dict, mapping_table: dict | None = None) -> dict:
        """
        원시 도면 데이터를 받아 정규화된 요소 목록을 반환합니다.

        입력:
          layout_data  : C# 형식 도면 JSON (str 또는 dict)
                         {
                           "entities": [{handle, type, layer, bbox, ...}, ...],
                           "layers":   ["A-WALL", ...],    # 선택
                           "blocks":   ["VALVE-GATE", ...] # 선택
                         }
          mapping_table: MappingAgent 출력 — term_map, style_map, entity_type_map 포함

        반환:
          {
            "elements": [
              {
                "id":           str,   # TAG_NAME or handle
                "handle":       str,   # 원본 CAD handle
                "type":         str,   # 전문 용어 (매핑 후)
                "raw_type":     str,   # 원본 CAD 엔티티 타입
                "layer":        str,
                "position":     {"x": float, "y": float},
                "diameter_mm":  float,
                "pressure_mpa": float,
                "slope_pct":    float,
                "material":     str,
                "attributes":   dict,  # BLOCK attributes 등
              },
              ...
            ]
          }
        """
        try:
            data = json.loads(layout_data) if isinstance(layout_data, str) else layout_data
        except (json.JSONDecodeError, TypeError) as e:
            if settings.CAD_JSON_DEBUG:
                logging.getLogger(__name__).info(
                    "[ParserAgent] JSON decode/type error: %s input_type=%s",
                    e,
                    type(layout_data).__name__,
                )
            return {"elements": [], "error": "layout_data 파싱 실패"}

        term_map: dict[str, str] = (mapping_table or {}).get("term_map", {})
        entity_type_map: dict[str, str] = (mapping_table or {}).get("entity_type_map", {})

        # 건축/배관 분리 스키마(pipe_split_v1): mep_review·arch_reference
        arch_raw: list = []
        layer_role_stats = None
        if isinstance(data, dict):
            layer_role_stats = data.get("layer_role_stats")
            if isinstance(data.get("mep_review"), dict):
                raw_entities = data["mep_review"].get("entities") or []
            else:
                raw_entities = data.get("entities") or data.get("elements") or []
            if isinstance(data.get("arch_reference"), dict):
                arch_raw = data["arch_reference"].get("entities") or []
        else:
            raw_entities = []

        if not raw_entities:
            raw_entities = data.get("entities") or data.get("elements") or [] if isinstance(data, dict) else []

        _log = logging.getLogger(__name__)
        if settings.CAD_JSON_DEBUG:
            _log.info(
                "[ParserAgent] layout top-level keys=%s mep_entities=%s arch_entities=%s",
                list(data.keys()) if isinstance(data, dict) else type(data).__name__,
                len(raw_entities),
                len(arch_raw),
            )

        parsed: list[dict] = []
        skipped_no_required = 0
        skipped_dim_or_hatch = 0
        for item in raw_entities:
            # 치수/해칭 여부 미리 확인 (로그용)
            _raw_t  = str(item.get("type", "")).upper()       if isinstance(item, dict) else ""
            _lyr    = str(item.get("layer", ""))              if isinstance(item, dict) else ""
            _blk    = str(item.get("block_name") or "")       if isinstance(item, dict) else ""
            _is_dim = (
                _raw_t in _SKIP_RAW_TYPES
                or bool(_lyr and _DIM_LAYER_RE.search(_lyr))
                or bool(_blk and _DIM_BLOCK_NAME_RE.search(_blk))
            )

            el = self._item_to_parsed_element(item, term_map, entity_type_map)
            if el is None:
                if _is_dim:
                    skipped_dim_or_hatch += 1
                else:
                    skipped_no_required += 1
                if (
                    settings.CAD_JSON_DEBUG
                    and isinstance(item, dict)
                    and not self._REQUIRED.issubset(item.keys())
                    and not _is_dim
                ):
                    _log.info(
                        "[ParserAgent] skip entity (need handle+type) keys=%s",
                        list(item.keys())[:24],
                    )
                continue
            parsed.append(el)

        arch_parsed: list[dict] = []
        for item in arch_raw:
            el = self._item_to_parsed_element(item, term_map, entity_type_map)
            if el is not None:
                arch_parsed.append(el)

        _log.info(
            "[ParserAgent] parsed=%s arch_parsed=%s skipped_missing=%s skipped_dim/hatch=%s",
            len(parsed),
            len(arch_parsed),
            skipped_no_required,
            skipped_dim_or_hatch,
        )
        if settings.CAD_JSON_DEBUG:
            for i, el in enumerate(parsed[:3]):
                ak = list((el.get("attributes") or {}).keys())[:16]
                _log.info(
                    "[ParserAgent] element[%s] id=%r handle=%r type=%r layer=%r pos=%s mat=%r attr_keys=%s",
                    i,
                    el.get("id"),
                    el.get("handle"),
                    el.get("type"),
                    el.get("layer"),
                    el.get("position"),
                    el.get("material"),
                    ak,
                )

        out: dict[str, Any] = {"elements": parsed}
        if arch_parsed:
            out["arch_elements"] = arch_parsed
        if layer_role_stats is not None:
            out["layer_role_stats"] = layer_role_stats
        if isinstance(data, dict):
            lr = data.get("layer_roles")
            if isinstance(lr, dict) and lr:
                out["layer_roles"] = lr
            li = data.get("layers_indexed")
            if isinstance(li, list) and li:
                out["layers_indexed"] = li
            sp = data.get("spatial_hints")
            if isinstance(sp, dict) and sp:
                out["spatial_hints"] = sp
        return out

    # ── 다중 객체 매핑 (공통 모듈 활용) ─────────────────────────────────────

    def map_texts_to_blocks(
        self,
        text_entities: list[dict],
        block_entities: list[dict],
        *,
        ambiguity_threshold: float = 10.0,
    ) -> list[MappingResult]:
        """
        (동기) 텍스트 엔티티 목록과 블록 엔티티 목록을 1:1 매핑합니다.

        모호한 경우(점수 차 ≤ ambiguity_threshold)는 result.is_ambiguous=True 로
        표시됩니다. 즉시 LLM fallback 이 필요하면 async_map_texts_to_blocks 를
        사용하세요.

        Returns:
            list[MappingResult]  — 텍스트 엔티티별 매핑 결과
        """
        results: list[MappingResult] = []
        for text_ent in text_entities:
            result = find_best_match(
                text_ent,
                block_entities,
                ambiguity_threshold=ambiguity_threshold,
                score_kwargs={"layer_bonus_config": _PIPING_LAYER_BONUS},
            )
            results.append(result)
        return results

    async def async_map_texts_to_blocks(
        self,
        text_entities: list[dict],
        block_entities: list[dict],
        *,
        ambiguity_threshold: float = 10.0,
    ) -> list[dict]:
        """
        (비동기) 텍스트-블록 자동 매핑 + 모호 케이스 LLM fallback.
        OOM 방지 전역 세마포어 및 label 필드 포함.

        Returns:
            [{"text_handle", "block_handle", "label", "score", "method"}, ...]
        """
        return await _map_texts_to_blocks_util(
            text_entities,
            block_entities,
            domain_hint="배관",
            layer_bonus_config=_PIPING_LAYER_BONUS,
            ambiguity_threshold=ambiguity_threshold,
        )

    # ── 정적 헬퍼 ────────────────────────────────────────────────────────────

    @staticmethod
    def _bbox_center(bbox: dict | None) -> dict | None:
        """bbox {x1, y1, x2, y2} → 중심 좌표"""
        if not isinstance(bbox, dict):
            return None
        try:
            return {
                "x": (float(bbox["x1"]) + float(bbox["x2"])) / 2,
                "y": (float(bbox["y1"]) + float(bbox["y2"])) / 2,
            }
        except (KeyError, TypeError, ValueError):
            return None

    @staticmethod
    def _to_float(value: Any) -> float:
        try:
            return float(
                str(value)
                .replace("mm", "").replace("MPa", "").replace("%", "")
                .replace("DN", "").replace("A", "").strip()
            )
        except (ValueError, TypeError):
            return 0.0

    @staticmethod
    def _parse_dn_size(size_str: str) -> float:
        """'DN50' → 50.0 / '50A' → 50.0 / '50' → 50.0"""
        m = re.search(r"(\d+(?:\.\d+)?)", str(size_str))
        return float(m.group(1)) if m else 0.0
