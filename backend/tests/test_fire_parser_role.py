"""Fire parser role scoring — bbox utility helpers."""
from __future__ import annotations
import pytest


def test_parse_bbox_x1_format():
    from backend.services.agents.fire.sub.review.parser import _parse_bbox
    entity = {"bbox": {"x1": 0.0, "y1": 10.0, "x2": 100.0, "y2": 110.0}}
    assert _parse_bbox(entity) == (0.0, 10.0, 100.0, 110.0)


def test_parse_bbox_min_format():
    from backend.services.agents.fire.sub.review.parser import _parse_bbox
    entity = {"bbox": {"min_x": 5.0, "min_y": 5.0, "max_x": 200.0, "max_y": 200.0}}
    assert _parse_bbox(entity) == (5.0, 5.0, 200.0, 200.0)


def test_parse_bbox_no_bbox_returns_none():
    from backend.services.agents.fire.sub.review.parser import _parse_bbox
    assert _parse_bbox({"bbox": None}) is None
    assert _parse_bbox({}) is None


def test_expand_bbox_adds_padding_all_sides():
    from backend.services.agents.fire.sub.review.parser import _expand_bbox
    result = _expand_bbox((100.0, 100.0, 200.0, 200.0), 50.0)
    assert result == (50.0, 50.0, 250.0, 250.0)


def test_bbox_contains_point_inside():
    from backend.services.agents.fire.sub.review.parser import _bbox_contains_point
    bbox = (0.0, 0.0, 200.0, 200.0)
    assert _bbox_contains_point(bbox, {"x": 100.0, "y": 100.0}) is True


def test_bbox_contains_point_on_edge():
    from backend.services.agents.fire.sub.review.parser import _bbox_contains_point
    bbox = (0.0, 0.0, 200.0, 200.0)
    assert _bbox_contains_point(bbox, {"x": 0.0, "y": 0.0}) is True


def test_bbox_contains_point_outside():
    from backend.services.agents.fire.sub.review.parser import _bbox_contains_point
    bbox = (0.0, 0.0, 200.0, 200.0)
    assert _bbox_contains_point(bbox, {"x": 300.0, "y": 100.0}) is False


def test_bbox_overlaps_overlapping():
    from backend.services.agents.fire.sub.review.parser import _bbox_overlaps
    a = (0.0, 0.0, 100.0, 100.0)
    b = (50.0, 50.0, 150.0, 150.0)
    assert _bbox_overlaps(a, b) is True


def test_bbox_overlaps_adjacent_touching():
    from backend.services.agents.fire.sub.review.parser import _bbox_overlaps
    a = (0.0, 0.0, 100.0, 100.0)
    b = (100.0, 0.0, 200.0, 100.0)
    assert _bbox_overlaps(a, b) is True


def test_bbox_overlaps_non_overlapping():
    from backend.services.agents.fire.sub.review.parser import _bbox_overlaps
    a = (0.0, 0.0, 100.0, 100.0)
    b = (200.0, 200.0, 300.0, 300.0)
    assert _bbox_overlaps(a, b) is False


# ── Task 2: aux region collection ──────────────────────────────────────────

def test_collect_aux_regions_bbox_text_with_padding():
    from backend.services.agents.fire.sub.review.parser import (
        _collect_aux_regions, _AUX_BBOX_PADDING,
    )
    entities = [{
        "raw_type": "TEXT",
        "text": "기호",
        "bbox": {"x1": 1000.0, "y1": 1000.0, "x2": 1200.0, "y2": 1050.0},
    }]
    aux_bboxes, aux_points = _collect_aux_regions(entities)
    assert len(aux_bboxes) == 1
    x1, y1, x2, y2 = aux_bboxes[0]
    assert x1 == 1000.0 - _AUX_BBOX_PADDING
    assert y1 == 1000.0 - _AUX_BBOX_PADDING
    assert x2 == 1200.0 + _AUX_BBOX_PADDING
    assert y2 == 1050.0 + _AUX_BBOX_PADDING
    assert aux_points == []


def test_collect_aux_regions_no_bbox_adds_point():
    from backend.services.agents.fire.sub.review.parser import _collect_aux_regions
    entities = [{
        "raw_type": "MTEXT",
        "text": "범례",
        "position": {"x": 1100.0, "y": 1100.0},
    }]
    aux_bboxes, aux_points = _collect_aux_regions(entities)
    assert aux_bboxes == []
    assert len(aux_points) == 1
    assert aux_points[0] == (1100.0, 1100.0)


def test_collect_aux_regions_non_aux_text_ignored():
    from backend.services.agents.fire.sub.review.parser import _collect_aux_regions
    entities = [{
        "raw_type": "TEXT",
        "text": "감지기 설치 기준",
        "bbox": {"x1": 0.0, "y1": 0.0, "x2": 100.0, "y2": 50.0},
    }]
    aux_bboxes, aux_points = _collect_aux_regions(entities)
    assert aux_bboxes == []
    assert aux_points == []


def test_collect_aux_regions_non_text_entity_ignored():
    from backend.services.agents.fire.sub.review.parser import _collect_aux_regions
    entities = [{
        "raw_type": "INSERT",
        "block_name": "범례블록",
        "bbox": {"x1": 0.0, "y1": 0.0, "x2": 100.0, "y2": 100.0},
    }]
    aux_bboxes, aux_points = _collect_aux_regions(entities)
    assert aux_bboxes == []


def test_collect_aux_regions_center_field_also_works():
    from backend.services.agents.fire.sub.review.parser import _collect_aux_regions
    entities = [{
        "raw_type": "MLEADER",
        "text": "NOTE",
        "center": {"x": 500.0, "y": 600.0},
    }]
    _, aux_points = _collect_aux_regions(entities)
    assert (500.0, 600.0) in aux_points


def test_count_block_names_counts_inserts():
    from backend.services.agents.fire.sub.review.parser import _count_block_names
    entities = [
        {"raw_type": "INSERT", "block_name": "AF-B6"},
        {"raw_type": "INSERT", "block_name": "AF-B6"},
        {"raw_type": "INSERT", "block_name": "SP-1"},
        {"raw_type": "TEXT",   "text": "AF-B6"},  # TEXT는 포함 안 됨
    ]
    counts = _count_block_names(entities)
    assert counts == {"AF-B6": 2, "SP-1": 1}


def test_count_block_names_empty_block_name_ignored():
    from backend.services.agents.fire.sub.review.parser import _count_block_names
    entities = [
        {"raw_type": "INSERT", "block_name": ""},
        {"raw_type": "BLOCK",  "block_name": None},
    ]
    counts = _count_block_names(entities)
    assert counts == {}


# ── Task 3: role scoring (TC-1 through TC-4) ───────────────────────────────

def _make_element(
    fire_category: str,
    layer: str,
    block_name: str,
    position: dict,
    bbox_dict: dict | None = None,
) -> dict:
    return {
        "fire_category": fire_category,
        "layer": layer,
        "raw_type": "INSERT",
        "block_name": block_name,
        "position": position,
        "bbox": bbox_dict,
    }


def test_tc1_floor_plan_detector_is_fire_equipment():
    """TC-1: 소방 계열 레이어 + 10회 반복 → fire_equipment"""
    from backend.services.agents.fire.sub.review.parser import _score_fire_object_role
    element = _make_element(
        fire_category="detector",
        layer="소방감지기",          # _FIRE_SIGNAL_RE 매칭
        block_name="AF-B6",
        position={"x": 5000.0, "y": 5000.0},
    )
    role, det_score, aux_score = _score_fire_object_role(element, [], [], {"AF-B6": 10})
    assert role == "fire_equipment"
    assert det_score == 4   # fire_category(+2) + layer(+1) + repeat(+1)
    assert aux_score == 0


def test_tc2_inside_legend_bbox_is_fire_aux():
    """TC-2: aux bbox 내부에 위치 + 1회만 등장 → fire_aux"""
    from backend.services.agents.fire.sub.review.parser import (
        _score_fire_object_role, _AUX_BBOX_PADDING,
    )
    element = _make_element(
        fire_category="detector",
        layer="in_f",
        block_name="AF-B6",
        position={"x": 1100.0, "y": 1100.0},
    )
    # "기호" 텍스트 bbox=(1000,1000,1200,1050) → padding 후 (200,200,2000,1850)
    aux_bboxes = [(1000.0 - _AUX_BBOX_PADDING, 1000.0 - _AUX_BBOX_PADDING,
                   1200.0 + _AUX_BBOX_PADDING, 1050.0 + _AUX_BBOX_PADDING)]
    role, det_score, aux_score = _score_fire_object_role(
        element, aux_bboxes, [], {"AF-B6": 1}
    )
    assert role == "fire_aux"
    assert aux_score >= 3
    assert det_score < 3


def test_tc3_conflict_is_unknown_fire_symbol():
    """TC-3: aux bbox 내부 + 소방 레이어 + 8회 반복 → unknown_fire_symbol (충돌)"""
    from backend.services.agents.fire.sub.review.parser import (
        _score_fire_object_role, _AUX_BBOX_PADDING,
    )
    element = _make_element(
        fire_category="detector",
        layer="소방감지기",           # _FIRE_SIGNAL_RE 매칭 → detector_score +1
        block_name="AF-B6",
        position={"x": 1100.0, "y": 1100.0},
    )
    aux_bboxes = [(1000.0 - _AUX_BBOX_PADDING, 1000.0 - _AUX_BBOX_PADDING,
                   1200.0 + _AUX_BBOX_PADDING, 1050.0 + _AUX_BBOX_PADDING)]
    role, det_score, aux_score = _score_fire_object_role(
        element, aux_bboxes, [], {"AF-B6": 8}
    )
    assert role == "unknown_fire_symbol"
    assert det_score >= 3   # fire_category(+2) + layer(+1) + repeat(+1)
    assert aux_score >= 3   # bbox 내부(+3) + single 없음(count=8)


def test_tc4_min_boundary_det2_aux2_is_fire_equipment():
    """TC-4: 최소 경계값 — det_score=2, aux_score=2 → fire_equipment 유지

    layer="범례": _AUX_TEXT_RE 매칭(aux +1), _FIRE_SIGNAL_RE 불일치(det +0)
    count=1: 단독 등장(aux +1), 반복 없음(det +0)
    공간 aux 신호 없음(aux_bboxes=[], aux_points=[])
    → det=2(fire_category+2만), aux=2(layer+1 + single+1)
    → "fire_category != unknown AND det>=2 AND aux<3" → fire_equipment
    """
    from backend.services.agents.fire.sub.review.parser import _score_fire_object_role
    element = _make_element(
        fire_category="detector",
        layer="범례",       # AUX 키워드이지만 FIRE_SIGNAL 아님
        block_name="AF-B6",
        position={"x": 5000.0, "y": 5000.0},
    )
    role, det_score, aux_score = _score_fire_object_role(
        element, [], [], {"AF-B6": 1}
    )
    assert det_score == 2   # fire_category(+2), layer 무신호(+0), repeat 없음(+0)
    assert aux_score == 2   # layer aux(+1), single 등장(+1), 공간 신호 없음
    assert role == "fire_equipment"


def test_unknown_fire_category_block_max_is_unknown_fire_symbol():
    """fire_category='unknown' BLOCK은 fire_equipment에 도달할 수 없다."""
    from backend.services.agents.fire.sub.review.parser import _score_fire_object_role
    element = _make_element(
        fire_category="unknown",
        layer="소방감지기",
        block_name="AF-B6",
        position={"x": 5000.0, "y": 5000.0},
    )
    role, det_score, _ = _score_fire_object_role(element, [], [], {"AF-B6": 10})
    assert role == "unknown_fire_symbol"  # fire_category="unknown" → fire_equipment 불가
    assert det_score == 2                # fire_category(+0) + layer(+1) + repeat(+1)


def test_aux_score_5_or_above_always_fire_aux():
    """aux_score >= 5이면 detector_score와 무관하게 fire_aux."""
    from backend.services.agents.fire.sub.review.parser import (
        _score_fire_object_role, _AUX_BBOX_PADDING,
    )
    element = _make_element(
        fire_category="detector",
        layer="범례",               # _AUX_TEXT_RE 매칭 → aux_score +1
        block_name="AF-B6",
        position={"x": 1100.0, "y": 1100.0},
    )
    # bbox 내부(+3) + layer aux(+1) + single(+1) = 5
    aux_bboxes = [(1000.0 - _AUX_BBOX_PADDING, 1000.0 - _AUX_BBOX_PADDING,
                   1200.0 + _AUX_BBOX_PADDING, 1050.0 + _AUX_BBOX_PADDING)]
    role, det_score, aux_score = _score_fire_object_role(
        element, aux_bboxes, [], {"AF-B6": 1}
    )
    assert role == "fire_aux"
    assert aux_score >= 5


# ── parse() raw_type 필드 우선순위 ──────────────────────────────────────────

def test_parse_uses_raw_type_field_over_type():
    """upstream이 raw_type만 보내는 경우(type 없음) INSERT로 정상 인식되어야 한다.
    그렇지 않으면 raw_type=""로 저장 → _assign_fire_object_roles에서 role=None(미스코어) 발생."""
    from backend.services.agents.fire.sub.review.parser import ParserAgent
    entity = {
        "handle": "R1",
        "raw_type": "INSERT",   # type 필드 없음 — upstream 일부 포맷
        "block_name": "AF-B6",
        "layer": "소방감지기",
        "center": {"x": 100.0, "y": 100.0},
    }
    mapping_table = {"term_map": {"AF-B6": "자동화재감지기"}, "entity_type_map": {}}
    result = ParserAgent().parse({"entities": [entity]}, mapping_table)

    el = result["elements"][0]
    assert el.get("raw_type") == "INSERT"        # raw_type 필드 올바르게 저장
    assert el.get("fire_object_role") is not None  # role scoring이 실행됨 (None이 아님)

def test_fire_mapping_af_prefix_promotes_af_b6_to_detector():
    """AF-B6 must resolve to a detector before role scoring can classify it as equipment."""
    from backend.services.agents.fire.sub.mapping import MappingAgent
    from backend.services.agents.fire.sub.review.parser import ParserAgent

    raw_layout = {
        "entities": [
            {
                "handle": "AF1",
                "type": "INSERT",
                "block_name": "AF-B6",
                "layer": "in_s",
                "center": {"x": 100.0, "y": 100.0},
            },
            {
                "handle": "AF2",
                "type": "INSERT",
                "block_name": "AF-B6",
                "layer": "in_s",
                "center": {"x": 200.0, "y": 100.0},
            },
            {
                "handle": "AF3",
                "type": "INSERT",
                "block_name": "AF-B6",
                "layer": "in_s",
                "center": {"x": 300.0, "y": 100.0},
            },
        ]
    }

    mapping_table = MappingAgent().execute(raw_layout)
    assert "감지" in mapping_table["term_map"]["AF-B6"]

    result = ParserAgent().parse(raw_layout, mapping_table)
    af_elements = [el for el in result["elements"] if el.get("block_name") == "AF-B6"]
    assert {el.get("fire_category") for el in af_elements} == {"detector"}
    assert {el.get("fire_object_role") for el in af_elements} == {"fire_equipment"}
    assert result["fire_topology"]["detector"]["unique_count"] == 3


# ── Task 4: integration tests (TC-5 through TC-8) ─────────────────────────

def _make_raw_layout(entities: list[dict]) -> dict:
    return {"entities": entities}


def _make_detector_entity(handle: str, x: float, y: float, layer: str = "소방감지기") -> dict:
    return {
        "handle": handle,
        "type": "INSERT",
        "raw_type": "INSERT",
        "block_name": "AF-B6",
        "layer": layer,
        "center": {"x": x, "y": y},
        "bbox": {"x1": x - 50, "y1": y - 50, "x2": x + 50, "y2": y + 50},
    }


def _make_legend_text(x: float, y: float) -> dict:
    return {
        "handle": "TXT-01",
        "type": "TEXT",
        "raw_type": "TEXT",
        "layer": "도면정보",
        "text": "기호",
        "center": {"x": x, "y": y},
        "bbox": {"x1": x - 20, "y1": y - 10, "x2": x + 20, "y2": y + 10},
    }


def test_tc5_fire_aux_excluded_from_topology():
    """TC-5: 범례 심볼은 topology nearest_distances에 포함되지 않는다."""
    from backend.services.agents.fire.sub.review.parser import ParserAgent
    real_detectors = [
        _make_detector_entity(f"D{i}", x=float(i * 2000), y=0.0)
        for i in range(5)
    ]
    legend_text = _make_legend_text(x=50000.0, y=0.0)
    legend_symbol = _make_detector_entity(
        "LEGEND-1", x=50100.0, y=0.0, layer="in_f"
    )
    entities = real_detectors + [legend_text, legend_symbol]
    mapping_table = {"term_map": {"AF-B6": "자동화재감지기"}, "entity_type_map": {}}

    result = ParserAgent().parse(_make_raw_layout(entities), mapping_table)

    detector_topo = result["fire_topology"]["detector"]
    assert detector_topo["unique_count"] == 5

    # 범례 심볼은 fire_equipment이 아니어야 함 (fire_aux 또는 unknown_fire_symbol)
    legend_el = next(el for el in result["elements"] if el.get("handle") == "LEGEND-1")
    assert legend_el.get("fire_object_role") != "fire_equipment"


def test_tc6_unknown_category_block_is_unknown_fire_symbol():
    """TC-6: mapping_table 미등록 블록 → fire_category='unknown' → unknown_fire_symbol"""
    from backend.services.agents.fire.sub.review.parser import ParserAgent
    entities = [
        {
            "handle": "X1",
            "type": "INSERT",
            "raw_type": "INSERT",
            "block_name": "AF-B6",
            "layer": "in_s",
            "center": {"x": 100.0, "y": 100.0},
        },
        {
            "handle": "X2",
            "type": "INSERT",
            "raw_type": "INSERT",
            "block_name": "AF-B6",
            "layer": "in_s",
            "center": {"x": 200.0, "y": 100.0},
        },
    ]
    result = ParserAgent().parse(
        _make_raw_layout(entities),
        {"term_map": {}, "entity_type_map": {}},
    )
    roles = [el.get("fire_object_role") for el in result["elements"]]
    assert all(r == "unknown_fire_symbol" for r in roles if r is not None)
    assert result["fire_topology"]["detector"]["unique_count"] == 0


def test_tc7_aux_points_too_far_do_not_affect_real_detectors():
    """TC-7: aux_point에서 _AUX_POINT_RADIUS 초과 거리 심볼은 point 신호를 받지 않는다."""
    from backend.services.agents.fire.sub.review.parser import ParserAgent
    legend_text = {
        "handle": "T1", "type": "TEXT", "raw_type": "TEXT",
        "text": "범례", "layer": "text",
        "center": {"x": 0.0, "y": 0.0},
    }
    detector = _make_detector_entity("D1", x=700.0, y=0.0)
    entities = [legend_text, detector]
    mapping_table = {"term_map": {"AF-B6": "자동화재감지기"}, "entity_type_map": {}}

    result = ParserAgent().parse(_make_raw_layout(entities), mapping_table)

    d_el = next(el for el in result["elements"] if el.get("handle") == "D1")
    assert d_el.get("fire_object_role") == "fire_equipment"
    # aux_point 근접 신호(+2)는 거리 초과로 미발동; count=1 단독 등장 신호(+1)만 가능
    assert d_el.get("_aux_score", 0) == 1  # count=1 단독등장(+1)만, point 신호(거리 700>500) 미발동


def test_tc8_non_block_entity_included_in_topology_by_default():
    """TC-8: 비-BLOCK 엔티티는 fire_object_role=None → topology에 포함."""
    from backend.services.agents.fire.sub.review.parser import _include_in_topology
    line_entity = {"fire_category": "sprinkler", "raw_type": "LINE"}
    assert _include_in_topology(line_entity) is True

    fire_equipment = {"fire_category": "detector", "fire_object_role": "fire_equipment"}
    assert _include_in_topology(fire_equipment) is True

    fire_aux = {"fire_category": "detector", "fire_object_role": "fire_aux"}
    assert _include_in_topology(fire_aux) is False

    unknown_sym = {"fire_category": "detector", "fire_object_role": "unknown_fire_symbol"}
    assert _include_in_topology(unknown_sym) is False


def test_tc8_non_block_entity_in_compute_nearest_distances():
    """TC-8 통합: LINE 엔티티가 _assign_fire_object_roles → _compute_nearest_distances 경로에서
    role=None으로 유지되고 실제로 topology 계산에 포함되는지 검증한다."""
    from backend.services.agents.fire.sub.review.parser import (
        _assign_fire_object_roles, _compute_nearest_distances,
    )
    # INSERT 2개 + LINE 1개 (모두 sprinkler 카테고리)
    elements = [
        {
            "fire_category": "sprinkler",
            "raw_type": "INSERT",
            "block_name": "SP-1",
            "layer": "소방",
            "position": {"x": 0.0, "y": 0.0},
        },
        {
            "fire_category": "sprinkler",
            "raw_type": "INSERT",
            "block_name": "SP-1",
            "layer": "소방",
            "position": {"x": 2000.0, "y": 0.0},
        },
        {
            "fire_category": "sprinkler",
            "raw_type": "LINE",   # 비-BLOCK: role=None 유지
            "block_name": "",
            "layer": "소방",
            "position": {"x": 1000.0, "y": 0.0},
        },
    ]
    _assign_fire_object_roles(elements, [], [], {"SP-1": 2})

    # LINE은 role=None (BLOCK/INSERT가 아님)
    assert elements[2].get("fire_object_role") is None

    # topology 계산에서 3개 모두 포함 (하위 호환)
    topo = _compute_nearest_distances(elements, "sprinkler", 2300.0)
    assert topo["unique_count"] == 3
