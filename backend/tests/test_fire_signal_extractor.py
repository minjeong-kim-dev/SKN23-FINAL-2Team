"""SignalExtractor 단위 테스트 — spacing_exceeded 신호만."""
from __future__ import annotations

from backend.services.agents.fire.sub.signal_extractor import SignalExtractor, SignalItem


def _make_parsed(violation_candidates: list[dict], cat: str = "sprinkler") -> dict:
    """fire_topology 구조를 가진 최소 parsed dict."""
    return {
        "elements": [],
        "fire_topology": {
            cat: {
                "violation_candidates": violation_candidates,
                "nearest_distances": [],
                "unique_count": 5,
                "raw_count": 5,
                "limit_mm": 2300.0,
            }
        },
    }


def test_no_violation_candidates_returns_empty():
    parsed = _make_parsed([])
    signals = SignalExtractor().extract(parsed)
    assert signals == []


def test_single_sprinkler_spacing_signal():
    candidate = {"head": "A1", "nearest_head": "A2", "distance_mm": 2800.0, "limit_mm": 2300.0}
    parsed = _make_parsed([candidate])
    signals = SignalExtractor().extract(parsed)

    assert len(signals) == 1
    s = signals[0]
    assert isinstance(s, SignalItem)
    assert s.equipment_id == "A1"
    assert s.fire_category == "sprinkler"
    assert s.signal_type == "spacing_exceeded"
    assert s.observed_value == 2800.0
    assert s.threshold == 2300.0


def test_detector_spacing_signal():
    candidate = {"head": "D1", "nearest_head": "D2", "distance_mm": 5000.0, "limit_mm": 4500.0}
    parsed = _make_parsed([candidate], cat="detector")
    signals = SignalExtractor().extract(parsed)

    assert len(signals) == 1
    assert signals[0].fire_category == "detector"
    assert signals[0].threshold == 4500.0


def test_multiple_categories_extracted():
    parsed = {
        "elements": [],
        "fire_topology": {
            "sprinkler": {
                "violation_candidates": [
                    {"head": "S1", "nearest_head": "S2", "distance_mm": 2500.0, "limit_mm": 2300.0}
                ],
                "nearest_distances": [], "unique_count": 3, "raw_count": 3, "limit_mm": 2300.0,
            },
            "extinguisher": {
                "violation_candidates": [
                    {"head": "E1", "nearest_head": "E2", "distance_mm": 21000.0, "limit_mm": 20000.0}
                ],
                "nearest_distances": [], "unique_count": 2, "raw_count": 2, "limit_mm": 20000.0,
            },
        },
    }
    signals = SignalExtractor().extract(parsed)
    assert len(signals) == 2
    cats = {s.fire_category for s in signals}
    assert cats == {"sprinkler", "extinguisher"}


def test_missing_head_id_skipped():
    candidate = {"head": "", "nearest_head": "A2", "distance_mm": 2800.0, "limit_mm": 2300.0}
    parsed = _make_parsed([candidate])
    signals = SignalExtractor().extract(parsed)
    assert signals == []


def test_context_contains_nearest_head():
    candidate = {"head": "A1", "nearest_head": "A2", "distance_mm": 2800.0, "limit_mm": 2300.0}
    parsed = _make_parsed([candidate])
    signals = SignalExtractor().extract(parsed)
    assert signals[0].context["nearest_head"] == "A2"


def test_missing_distance_mm_skipped():
    """distance_mm가 없거나 0이면 신호를 생성하지 않는다."""
    candidate_no_distance = {"head": "A1", "nearest_head": "A2", "limit_mm": 2300.0}
    parsed = _make_parsed([candidate_no_distance])
    signals = SignalExtractor().extract(parsed)
    assert signals == []


# ── Task 2 신규 테스트 ──────────────────────────────────────────────────────

def _make_parsed_with_nearest(nearest_distances: list[dict], cat: str = "sprinkler") -> dict:
    """nearest_distances가 있는 최소 parsed dict (violation_candidates는 비어 있음)."""
    return {
        "elements": [],
        "fire_topology": {
            cat: {
                "violation_candidates": [],
                "nearest_distances": nearest_distances,
                "unique_count": 5,
                "raw_count": 5,
                "limit_mm": 2300.0,
            }
        },
    }


def test_nearest_distances_produces_spacing_observed():
    """nearest_distances가 있으면 signal_type='spacing_observed' 신호를 생성한다."""
    parsed = _make_parsed_with_nearest([
        {"head": "A1", "nearest_head": "A2", "distance_mm": 2200.0}
    ])
    signals = SignalExtractor().extract(parsed)

    assert len(signals) == 1
    s = signals[0]
    assert s.signal_type == "spacing_observed"
    assert s.observed_value == 2200.0
    assert s.threshold is None
    assert s.equipment_id == "A1"
    assert s.context["nearest_head"] == "A2"


def test_nearest_distances_takes_priority_over_violation_candidates():
    """nearest_distances와 violation_candidates 모두 있으면 nearest_distances 경로만 사용한다."""
    parsed = {
        "elements": [],
        "fire_topology": {
            "sprinkler": {
                "nearest_distances": [
                    {"head": "A1", "nearest_head": "A2", "distance_mm": 2200.0}
                ],
                "violation_candidates": [
                    {"head": "B1", "nearest_head": "B2", "distance_mm": 2800.0, "limit_mm": 2300.0}
                ],
                "unique_count": 5, "raw_count": 5, "limit_mm": 2300.0,
            }
        },
    }
    signals = SignalExtractor().extract(parsed)

    assert len(signals) == 1
    assert signals[0].signal_type == "spacing_observed"
    assert signals[0].equipment_id == "A1"


def test_nearest_distances_zero_distance_skipped():
    """distance_mm=0인 항목은 신호를 생성하지 않는다."""
    parsed = _make_parsed_with_nearest([
        {"head": "A1", "nearest_head": "A2", "distance_mm": 0.0}
    ])
    signals = SignalExtractor().extract(parsed)
    assert signals == []
