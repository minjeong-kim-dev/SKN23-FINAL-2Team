"""
File    : backend/tests/test_fire_revision.py
Description : RevisionAgent.calculate_fix() — spacing_error CREATE_BLOCK 자동 수정 테스트

CREATE_BLOCK 생성 조건 (전부 충족해야 함):
  - fire_category == "detector"
  - block_name 비어 있지 않음
  - layer 비어 있지 않음
  - 자신과 인접 설비의 좌표가 모두 있음
위 조건 중 하나라도 미충족 시 manual_review 반환.
"""

import pytest
from backend.services.agents.fire.sub.review.revision import RevisionAgent


@pytest.fixture
def agent():
    return RevisionAgent()


# ── TC-1: 정상 케이스 — 모든 조건 충족 → CREATE_BLOCK ─────────────────────────

def test_detector_with_full_data_returns_create_block(agent):
    violations = [
        {
            "equipment_id": "A1",
            "violation_type": "spacing_error",
            "current_value": "12000mm",
            "required_value": "9000mm 이하",
            "reference_rule": "NFSC 203",
        }
    ]
    current_layout = {
        "A1": {"x": 0.0, "y": 0.0},
        "A2": {"x": 12000.0, "y": 0.0},
    }
    neighbor_map = {"A1": "A2"}
    element_meta = {
        "A1": {"block_name": "AF-B6", "layer": "in_s", "fire_category": "detector"},
    }

    fixes = agent.calculate_fix(
        violations, current_layout,
        neighbor_map=neighbor_map,
        element_meta=element_meta,
    )

    assert len(fixes) == 1
    pf = fixes[0]["proposed_fix"]
    assert pf["type"] == "CREATE_BLOCK"
    assert pf["action"] == "CREATE_BLOCK"
    assert pf["new_block_name"] == "AF-B6"
    assert pf["base_x"] == pytest.approx(6000.0)
    assert pf["base_y"] == pytest.approx(0.0)
    assert pf["new_layer"] == "in_s"
    assert pf["modification_tier"] == 3


# ── TC-2: sprinkler spacing_error → manual_review (detector 전용) ─────────────

def test_sprinkler_spacing_error_returns_manual_review(agent):
    violations = [
        {
            "equipment_id": "S1",
            "violation_type": "spacing_error",
            "current_value": "3500mm",
            "required_value": "2600mm 이하",
        }
    ]
    current_layout = {
        "S1": {"x": 0.0, "y": 0.0},
        "S2": {"x": 3500.0, "y": 0.0},
    }
    neighbor_map = {"S1": "S2"}
    element_meta = {
        "S1": {"block_name": "SPR-01", "layer": "SPRINKLER", "fire_category": "sprinkler"},
    }

    fixes = agent.calculate_fix(
        violations, current_layout,
        neighbor_map=neighbor_map,
        element_meta=element_meta,
    )

    pf = fixes[0]["proposed_fix"]
    assert pf["action"] == "manual_review"
    assert "detector" in pf["reason"]


# ── TC-3: fire_category 미분류(빈 문자열) → manual_review ────────────────────

def test_spacing_error_no_element_meta_returns_manual_review(agent):
    violations = [
        {
            "equipment_id": "E1",
            "violation_type": "spacing_error",
            "current_value": "11000mm",
            "required_value": "9000mm 이하",
        }
    ]
    current_layout = {
        "E1": {"x": 0.0, "y": 0.0},
        "E2": {"x": 11000.0, "y": 0.0},
    }
    neighbor_map = {"E1": "E2"}

    fixes = agent.calculate_fix(violations, current_layout, neighbor_map=neighbor_map)

    pf = fixes[0]["proposed_fix"]
    assert pf["action"] == "manual_review"


# ── TC-4: detector + block_name 없음 → manual_review ─────────────────────────

def test_detector_missing_block_name_returns_manual_review(agent):
    violations = [
        {
            "equipment_id": "A1",
            "violation_type": "spacing_error",
            "current_value": "12000mm",
            "required_value": "9000mm 이하",
        }
    ]
    current_layout = {
        "A1": {"x": 0.0, "y": 0.0},
        "A2": {"x": 12000.0, "y": 0.0},
    }
    neighbor_map = {"A1": "A2"}
    element_meta = {
        "A1": {"block_name": "", "layer": "in_s", "fire_category": "detector"},
    }

    fixes = agent.calculate_fix(
        violations, current_layout,
        neighbor_map=neighbor_map,
        element_meta=element_meta,
    )

    pf = fixes[0]["proposed_fix"]
    assert pf["action"] == "manual_review"
    assert "블록" in pf["reason"]


# ── TC-5: detector + layer 없음 → manual_review ───────────────────────────────

def test_detector_missing_layer_returns_manual_review(agent):
    violations = [
        {
            "equipment_id": "A1",
            "violation_type": "spacing_error",
            "current_value": "12000mm",
            "required_value": "9000mm 이하",
        }
    ]
    current_layout = {
        "A1": {"x": 0.0, "y": 0.0},
        "A2": {"x": 12000.0, "y": 0.0},
    }
    neighbor_map = {"A1": "A2"}
    element_meta = {
        "A1": {"block_name": "AF-B6", "layer": "", "fire_category": "detector"},
    }

    fixes = agent.calculate_fix(
        violations, current_layout,
        neighbor_map=neighbor_map,
        element_meta=element_meta,
    )

    pf = fixes[0]["proposed_fix"]
    assert pf["action"] == "manual_review"
    assert "레이어" in pf["reason"]


# ── TC-6: detector + nearest_pos 미발견 → manual_review (좌표 없음) ───────────

def test_detector_missing_nearest_coords_returns_manual_review(agent):
    violations = [
        {
            "equipment_id": "A1",
            "violation_type": "spacing_error",
            "current_value": "12000mm",
            "required_value": "9000mm 이하",
        }
    ]
    current_layout = {"A1": {"x": 0.0, "y": 0.0}}
    neighbor_map = {"A1": "A2"}  # A2 는 current_layout 에 없음
    element_meta = {
        "A1": {"block_name": "AF-B6", "layer": "in_s", "fire_category": "detector"},
    }

    fixes = agent.calculate_fix(
        violations, current_layout,
        neighbor_map=neighbor_map,
        element_meta=element_meta,
    )

    pf = fixes[0]["proposed_fix"]
    assert pf["action"] == "manual_review"
    assert "좌표 없음" in pf["reason"]


# ── TC-7: 비-spacing 위반은 기존 핸들러로 처리 ────────────────────────────────

def test_quantity_error_uses_add_equipment_handler(agent):
    violations = [
        {
            "equipment_id": "B1",
            "violation_type": "quantity_error",
            "reason": "스프링클러 2개 부족",
            "reference_rule": "NFSC 103",
            "required_value": "5개 이상",
        }
    ]
    current_layout = {"B1": {"x": 500.0, "y": 300.0}}

    fixes = agent.calculate_fix(violations, current_layout)

    pf = fixes[0]["proposed_fix"]
    assert pf["action"] == "add_equipment"
    assert pf["anchor_position"] == {"x": 500.0, "y": 300.0}


# ── TC-8: 중간 지점 좌표 계산 정확도 ──────────────────────────────────────────

def test_spacing_error_midpoint_calculation_accuracy(agent):
    violations = [
        {
            "equipment_id": "D1",
            "violation_type": "spacing_error",
            "current_value": "10000mm",
            "required_value": "9000mm 이하",
        }
    ]
    current_layout = {
        "D1": {"x": 1000.0, "y": 2000.0},
        "D2": {"x": 5000.0, "y": 8000.0},
    }
    neighbor_map = {"D1": "D2"}
    element_meta = {
        "D1": {"block_name": "DET-01", "layer": "FIRE", "fire_category": "detector"},
    }

    fixes = agent.calculate_fix(
        violations, current_layout,
        neighbor_map=neighbor_map,
        element_meta=element_meta,
    )

    pf = fixes[0]["proposed_fix"]
    assert pf["type"] == "CREATE_BLOCK"
    assert pf["base_x"] == pytest.approx(3000.0)
    assert pf["base_y"] == pytest.approx(5000.0)


# ── TC-9: CREATE_BLOCK 반환값 필드 완전성 체크 ────────────────────────────────

def test_create_block_has_all_required_fields(agent):
    violations = [
        {
            "equipment_id": "F1",
            "violation_type": "spacing_error",
            "current_value": "10000mm",
            "required_value": "9000mm 이하",
            "reference_rule": "NFSC 203 제7조",
        }
    ]
    current_layout = {
        "F1": {"x": 0.0, "y": 0.0},
        "F2": {"x": 10000.0, "y": 0.0},
    }
    neighbor_map = {"F1": "F2"}
    element_meta = {
        "F1": {"block_name": "DET-SMK", "layer": "FIRE_DET", "fire_category": "detector"},
    }

    fixes = agent.calculate_fix(
        violations, current_layout,
        neighbor_map=neighbor_map,
        element_meta=element_meta,
    )

    pf = fixes[0]["proposed_fix"]
    for field in (
        "type", "action", "new_block_name", "base_x", "base_y", "new_layer",
        "modification_tier", "reason", "current_value", "required_value", "reference_rule",
    ):
        assert field in pf, f"필드 누락: {field}"
    assert pf["current_value"] == "10000mm"
    assert pf["required_value"] == "9000mm 이하"
    assert pf["reference_rule"] == "NFSC 203 제7조"
