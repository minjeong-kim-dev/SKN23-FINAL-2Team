"""RuleSlot dataclass + comparator 방향 + YAML 로더 단위 테스트."""
from __future__ import annotations

from backend.services.agents.fire.rule_slots.rule_slot import (
    RuleSlot,
    is_violated,
    load_rule_slots,
    find_slot,
)


# ── is_violated 방향 테스트 ───────────────────────────────────────────────────

def test_lte_within_limit_is_not_violated():
    slot = RuleSlot(
        rule_id="test", rule_topic="test", equipment_category="sprinkler",
        candidate_type="spacing", measure_type="distance", unit="mm",
        comparator="lte", threshold=2300.0, condition_text="",
        source_type="nfsc", priority=10,
    )
    assert is_violated(slot, 2300.0) is False  # 경계값: 정상
    assert is_violated(slot, 2299.9) is False  # 기준 이하: 정상


def test_lte_exceeds_limit_is_violated():
    slot = RuleSlot(
        rule_id="test", rule_topic="test", equipment_category="sprinkler",
        candidate_type="spacing", measure_type="distance", unit="mm",
        comparator="lte", threshold=2300.0, condition_text="",
        source_type="nfsc", priority=10,
    )
    assert is_violated(slot, 2300.1) is True   # 초과: 위반
    assert is_violated(slot, 3500.0) is True


def test_gte_within_limit_is_not_violated():
    slot = RuleSlot(
        rule_id="test", rule_topic="test", equipment_category="hydrant",
        candidate_type="spacing", measure_type="distance", unit="mm",
        comparator="gte", threshold=500.0, condition_text="",
        source_type="nfsc", priority=10,
    )
    assert is_violated(slot, 500.0) is False
    assert is_violated(slot, 600.0) is False


def test_gte_below_limit_is_violated():
    slot = RuleSlot(
        rule_id="test", rule_topic="test", equipment_category="hydrant",
        candidate_type="spacing", measure_type="distance", unit="mm",
        comparator="gte", threshold=500.0, condition_text="",
        source_type="nfsc", priority=10,
    )
    assert is_violated(slot, 499.9) is True


# ── YAML 로더 테스트 ─────────────────────────────────────────────────────────

def test_load_nfsc_defaults_returns_list():
    slots = load_rule_slots()
    assert isinstance(slots, list)
    assert len(slots) >= 3


def test_load_nfsc_defaults_spacing_sprinkler_exists():
    slots = load_rule_slots()
    slot = find_slot(slots, "sprinkler", "spacing")
    assert slot is not None
    assert slot.threshold == 2300.0
    assert slot.comparator == "lte"
    assert slot.unit == "mm"


def test_load_nfsc_defaults_spacing_detector_exists():
    slots = load_rule_slots()
    slot = find_slot(slots, "detector", "spacing")
    assert slot is not None
    assert slot.threshold == 4500.0


def test_load_nfsc_defaults_spacing_extinguisher_exists():
    slots = load_rule_slots()
    slot = find_slot(slots, "extinguisher", "spacing")
    assert slot is not None
    assert slot.threshold == 20000.0


# ── find_slot 우선순위 테스트 ────────────────────────────────────────────────

def test_find_slot_returns_highest_priority():
    """동일 category+type에 대해 priority 높은 슬롯을 반환해야 한다."""
    slots = [
        RuleSlot("a", "t", "sprinkler", "spacing", "distance", "mm",
                 "lte", 2300.0, "", "nfsc", 10),
        RuleSlot("b", "t", "sprinkler", "spacing", "distance", "mm",
                 "lte", 2000.0, "", "project_spec", 20),  # 더 높은 우선순위
    ]
    found = find_slot(slots, "sprinkler", "spacing")
    assert found.rule_id == "b"
    assert found.threshold == 2000.0


def test_find_slot_returns_none_when_no_match():
    slots = [
        RuleSlot("a", "t", "sprinkler", "spacing", "distance", "mm",
                 "lte", 2300.0, "", "nfsc", 10),
    ]
    assert find_slot(slots, "detector", "spacing") is None
    assert find_slot([], "sprinkler", "spacing") is None


def test_load_rule_slots_returns_empty_on_missing_file():
    import pathlib
    result = load_rule_slots(pathlib.Path("nonexistent_path_xyz.yaml"))
    assert result == []
