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
    LayerBonusConfig,
    MappingResult,
    auto_map_entities,
    find_best_match,
)

# 배관 도메인 레이어 보너스 설정 (공통 모듈을 도메인 파라미터로 특화)
_PIPING_LAYER_BONUS = LayerBonusConfig(block_layer="L4", text_layer="TEX", bonus=20.0)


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
        attrs = item.get("attributes") or {}
        equipment_id = str(attrs.get("TAG_NAME") or handle)
        block_name = str(item.get("block_name") or "")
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
        for k in ("start", "end", "bbox"):
            if k in item:
                out_el[k] = item[k]
                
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

        # 건축/배관 분리 스키마(piping_split_v1): mep_review·arch_reference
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
        for item in raw_entities:
            el = self._item_to_parsed_element(item, term_map, entity_type_map)
            if el is None:
                skipped_no_required += 1
                if (
                    settings.CAD_JSON_DEBUG
                    and isinstance(item, dict)
                    and not self._REQUIRED.issubset(item.keys())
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

        if settings.CAD_JSON_DEBUG:
            _log.info(
                "[ParserAgent] parsed=%s arch_parsed=%s skipped_missing=%s",
                len(parsed),
                len(arch_parsed),
                skipped_no_required,
            )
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

        Returns:
            [
                {
                    "text_handle":  str,
                    "block_handle": str,
                    "score":        float,
                    "method":       "auto" | "llm_fallback",
                },
                ...
            ]
        """
        return await auto_map_entities(
            text_entities,
            block_entities,
            ambiguity_threshold=ambiguity_threshold,
            domain_hint="배관",
            score_kwargs={"layer_bonus_config": _PIPING_LAYER_BONUS},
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
