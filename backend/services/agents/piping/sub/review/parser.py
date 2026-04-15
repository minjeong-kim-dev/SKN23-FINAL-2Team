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
"""

import json
import re
from typing import Any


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
        except (json.JSONDecodeError, TypeError):
            return {"elements": [], "error": "layout_data 파싱 실패"}

        term_map: dict[str, str] = (mapping_table or {}).get("term_map", {})
        entity_type_map: dict[str, str] = (mapping_table or {}).get("entity_type_map", {})

        # C# 형식("entities") 과 내부 형식("elements") 모두 허용
        raw_entities: list = data.get("entities") or data.get("elements") or []

        parsed = []
        for item in raw_entities:
            if not self._REQUIRED.issubset(item.keys()):
                continue

            handle   = str(item["handle"])
            raw_type = str(item["type"])
            layer    = str(item.get("layer", ""))
            attrs    = item.get("attributes") or {}

            # ── equipment_id: TAG_NAME 속성 우선, 없으면 handle ──────────────
            equipment_id = str(attrs.get("TAG_NAME") or handle)

            # ── 전문 용어 변환 우선순위:
            #    block_name > layer > raw_type (entity_type_map) > raw_type 그대로
            block_name = str(item.get("block_name") or "")
            resolved_type = (
                term_map.get(block_name)
                or term_map.get(layer)
                or entity_type_map.get(raw_type.upper())
                or raw_type
            )

            # ── position 파생 (타입별 우선순위) ─────────────────────────────
            position = (
                item.get("center")          # CIRCLE / ARC / ELLIPSE
                or item.get("insert_point") # BLOCK / MTEXT / TEXT
                or item.get("start")        # LINE / MLEADER
                or self._bbox_center(item.get("bbox"))  # 공통 fallback
                or {"x": 0.0, "y": 0.0}
            )

            # ── diameter 파생 ────────────────────────────────────────────────
            diameter_mm = (
                self._to_float(item.get("diameter"))            # CIRCLE 직접 값
                or self._to_float(item.get("radius", 0)) * 2   # ARC / CIRCLE radius
                or self._parse_dn_size(attrs.get("SIZE", ""))   # BLOCK 속성 "DN50" 등
            )

            # ── pressure / slope ─────────────────────────────────────────────
            pressure_mpa = self._to_float(
                attrs.get("PRESSURE") or item.get("pressure", 0)
            )
            slope_pct = self._to_float(
                attrs.get("SLOPE") or item.get("slope", 0)
            )

            # ── material ─────────────────────────────────────────────────────
            material = str(
                item.get("material")
                or attrs.get("MATERIAL")
                or attrs.get("MAT")
                or "UNKNOWN"
            )

            parsed.append({
                "id":           equipment_id,
                "handle":       handle,
                "type":         resolved_type,
                "raw_type":     raw_type,
                "layer":        layer,
                "position":     position,
                "diameter_mm":  diameter_mm,
                "pressure_mpa": pressure_mpa,
                "slope_pct":    slope_pct,
                "material":     material,
                "attributes":   attrs,
            })

        return {"elements": parsed}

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
