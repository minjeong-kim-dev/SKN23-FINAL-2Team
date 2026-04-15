"""
File    : backend/services/agents/architecture/sub/review/parser.py
Author  : 김다빈
WBS     : AI-05 (건축 도메인 에이전트)
Create  : 2026-04-15

Description :
    CadDrawingData JSON(entities 배열)을 건축 검토용 구조체로 변환.
    CadDataExtractor가 출력한 handle/type/layer/bbox 기반 필드를 그대로 사용.

    추출 범주:
        walls       — POLYLINE (constant_width > 0 또는 WALL 레이어)
        spaces      — HATCH (hatch_area 보유)
        openings    — BLOCK (door/window 블록명 패턴)
        dimensions  — DIMENSION (measurement 보유)
        annotations — MTEXT / TEXT

    drawing_unit 변환:
        mm(기본) 기준으로 통일. cm×10, m×1000, inch×25.4, feet×304.8.
"""

import re
from typing import Any

# 단위별 mm 변환 계수
_UNIT_TO_MM: dict[str, float] = {
    "mm": 1.0,
    "cm": 10.0,
    "m":  1000.0,
    "inch": 25.4,
    "feet": 304.8,
    "unknown": 1.0,  # 단위 불명 시 그대로 사용
}

# 문 블록명 패턴 (대소문자 무시)
_DOOR_PATTERN  = re.compile(r"(door|문|도어|dr[-_]?)", re.IGNORECASE)
_WIN_PATTERN   = re.compile(r"(window|창문|창호|win[-_]?|wd[-_]?)", re.IGNORECASE)
_STAIR_PATTERN = re.compile(r"(stair|계단|st[-_]?)", re.IGNORECASE)
# 벽체 레이어 패턴
_WALL_LAYER    = re.compile(r"(wall|벽|WALL|W[-_])", re.IGNORECASE)


def _to_mm(value: float | None, factor: float) -> float | None:
    if value is None:
        return None
    return value * factor


class ArchParserAgent:
    """
    CadDrawingData JSON → ArchDrawingContext 변환기.
    ComplianceAgent가 소비할 수 있는 범주별 엔티티 목록을 반환합니다.
    """

    def parse(self, drawing_data: dict[str, Any]) -> dict[str, Any]:
        """
        Parameters
        ----------
        drawing_data : CadDrawingData JSON dict
            {drawing_unit, layer_count, entity_count, layers, entities}

        Returns
        -------
        ArchDrawingContext dict:
            {drawing_unit, unit_factor, walls, spaces, openings,
             dimensions, annotations, raw_entities}
        """
        unit   = drawing_data.get("drawing_unit", "unknown")
        factor = _UNIT_TO_MM.get(unit, 1.0)
        entities: list[dict] = drawing_data.get("entities", [])

        walls:       list[dict] = []
        spaces:      list[dict] = []
        openings:    list[dict] = []
        dimensions:  list[dict] = []
        annotations: list[dict] = []

        for ent in entities:
            etype = (ent.get("type") or "").upper()
            layer = ent.get("layer") or ""
            handle = ent.get("handle") or ""
            bbox  = ent.get("bbox")

            if etype in ("LWPOLYLINE", "POLYLINE", "2DPOLYLINE"):
                cw = ent.get("constant_width") or 0.0
                area = ent.get("area")
                is_wall = (cw and cw > 0) or bool(_WALL_LAYER.search(layer))
                if is_wall:
                    walls.append({
                        "handle":   handle,
                        "layer":    layer,
                        "bbox":     bbox,
                        "thickness_mm": _to_mm(cw or None, factor),
                        "length_mm":    _to_mm(ent.get("perimeter") or ent.get("length"), factor),
                        "area_mm2":     _to_mm(area, factor) if area else None,
                        "is_closed":    ent.get("is_closed", False),
                    })
                elif ent.get("is_closed") and area:
                    # 닫힌 폴리라인 → 공간 윤곽으로도 처리
                    spaces.append({
                        "handle":  handle,
                        "layer":   layer,
                        "bbox":    bbox,
                        "area_mm2": _to_mm(area, factor),
                        "source":  "polyline",
                    })

            elif etype == "HATCH":
                ha = ent.get("hatch_area")
                if ha:
                    spaces.append({
                        "handle":       handle,
                        "layer":        layer,
                        "bbox":         bbox,
                        "area_mm2":     _to_mm(ha, factor),
                        "pattern_name": ent.get("pattern_name"),
                        "source":       "hatch",
                    })

            elif etype == "INSERT":
                bn = ent.get("block_name") or ""
                cat = "unknown"
                if _DOOR_PATTERN.search(bn) or _DOOR_PATTERN.search(layer):
                    cat = "door"
                elif _WIN_PATTERN.search(bn) or _WIN_PATTERN.search(layer):
                    cat = "window"
                elif _STAIR_PATTERN.search(bn) or _STAIR_PATTERN.search(layer):
                    cat = "stair"
                openings.append({
                    "handle":       handle,
                    "layer":        layer,
                    "bbox":         bbox,
                    "block_name":   bn,
                    "category":     cat,
                    "insert_point": ent.get("insert_point"),
                    "rotation":     ent.get("rotation"),
                    "scale_x":      ent.get("scale_x"),
                    "scale_y":      ent.get("scale_y"),
                    "attributes":   ent.get("attributes"),
                })

            elif etype == "DIMENSION":
                m = ent.get("measurement")
                dimensions.append({
                    "handle":       handle,
                    "layer":        layer,
                    "bbox":         bbox,
                    "measurement_mm": _to_mm(m, factor) if m is not None else None,
                    "dim_text":     ent.get("dim_text"),
                    "dim_type":     ent.get("dim_type"),
                    "xline1_point": ent.get("xline1_point"),
                    "xline2_point": ent.get("xline2_point"),
                })

            elif etype in ("TEXT", "MTEXT"):
                annotations.append({
                    "handle":      handle,
                    "layer":       layer,
                    "bbox":        bbox,
                    "text":        ent.get("text") or "",
                    "text_height": ent.get("text_height"),
                })

        return {
            "drawing_unit": unit,
            "unit_factor":  factor,
            "walls":        walls,
            "spaces":       spaces,
            "openings":     openings,
            "dimensions":   dimensions,
            "annotations":  annotations,
            "raw_entity_count": len(entities),
        }
