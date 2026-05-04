"""CandidateGenerator 단위 테스트."""
from __future__ import annotations

from backend.services.agents.fire.sub.signal_extractor import SignalItem
from backend.services.agents.fire.sub.candidate_generator import CandidateGenerator, CandidateItem
from backend.services.agents.fire.rule_slots.rule_slot import RuleSlot


def _make_sprinkler_slot(threshold: float = 2300.0) -> RuleSlot:
    return RuleSlot(
        rule_id="NFSC-103", rule_topic="스프링클러 간격",
        equipment_category="sprinkler", candidate_type="spacing",
        measure_type="distance", unit="mm", comparator="lte",
        threshold=threshold, condition_text="", source_type="nfsc", priority=10,
    )


def _make_signal(distance_mm: float, cat: str = "sprinkler") -> SignalItem:
    return SignalItem(
        equipment_id="A1",
        fire_category=cat,
        signal_type="spacing_exceeded",
        observed_value=distance_mm,
        threshold=2300.0,
        context={"nearest_head": "A2"},
    )


def test_spacing_exceeded_hard_when_violated():
    slot = _make_sprinkler_slot(2300.0)
    signal = _make_signal(2800.0)  # 2800 > 2300 → 위반
    gen = CandidateGenerator(rule_slots=[slot])
    candidates = gen.generate([signal])

    assert len(candidates) == 1
    c = candidates[0]
    assert isinstance(c, CandidateItem)
    assert c.candidate_type == "spacing"
    assert c.candidate_strength == "hard"
    assert c.numeric_violation is True
    assert c.enabled is True
    assert c.severity_hint == "CRITICAL"


def test_spacing_not_violated_gives_no_candidate():
    slot = _make_sprinkler_slot(2300.0)
    signal = _make_signal(2200.0)  # 2200 < 2300 → 정상
    gen = CandidateGenerator(rule_slots=[slot])
    candidates = gen.generate([signal])

    assert len(candidates) == 0  # 정상이면 후보 생성 안 함


def test_no_matching_slot_gives_soft():
    signal = _make_signal(2800.0, cat="pump")  # pump에 대한 슬롯 없음
    gen = CandidateGenerator(rule_slots=[])
    candidates = gen.generate([signal])

    assert len(candidates) == 1
    c = candidates[0]
    assert c.candidate_strength == "soft"
    assert c.numeric_violation is False


def test_candidate_id_format():
    slot = _make_sprinkler_slot()
    signal = _make_signal(2800.0)
    signal.equipment_id = "HANDLE-123"
    gen = CandidateGenerator(rule_slots=[slot])
    candidates = gen.generate([signal])

    assert candidates[0].candidate_id == "spacing-sprinkler-HANDLE-123"


def test_evidence_stored_on_candidate():
    slot = _make_sprinkler_slot()
    signal = _make_signal(2800.0)
    gen = CandidateGenerator(rule_slots=[slot])
    candidates = gen.generate([signal])

    assert candidates[0].evidence is signal


def test_empty_signals_returns_empty():
    gen = CandidateGenerator(rule_slots=[_make_sprinkler_slot()])
    assert gen.generate([]) == []


def test_unknown_signal_type_is_dropped():
    """spacing_exceeded 외 signal_type은 후보를 생성하지 않는다."""
    signal = SignalItem(
        equipment_id="X1", fire_category="sprinkler",
        signal_type="height_missing",  # Phase 2 신호 타입
        observed_value=100.0, threshold=None,
    )
    gen = CandidateGenerator(rule_slots=[_make_sprinkler_slot()])
    assert gen.generate([signal]) == []


def test_boundary_value_at_threshold_is_not_violated():
    """observed_value == threshold이면 위반 아님 → 후보 없음."""
    slot = _make_sprinkler_slot(2300.0)
    signal = _make_signal(2300.0)  # 정확히 경계값
    gen = CandidateGenerator(rule_slots=[slot])
    assert gen.generate([signal]) == []


def test_observed_value_none_does_not_raise():
    """observed_value=None이어도 오류 없이 처리된다."""
    slot = _make_sprinkler_slot(2300.0)
    signal = SignalItem(
        equipment_id="A1", fire_category="sprinkler",
        signal_type="spacing_exceeded", observed_value=None, threshold=2300.0,
    )
    gen = CandidateGenerator(rule_slots=[slot])
    # None → 0.0으로 처리 → observed <= 0 → 후보 없음
    candidates = gen.generate([signal])
    assert candidates == []


# ── Task 1 신규 테스트 ──────────────────────────────────────────────────────

def _make_spacing_observed_signal(distance_mm: float, cat: str = "sprinkler") -> SignalItem:
    return SignalItem(
        equipment_id="A1",
        fire_category=cat,
        signal_type="spacing_observed",
        observed_value=distance_mm,
        threshold=None,
        context={"nearest_head": "A2"},
    )


def _make_project_spec_slot(threshold: float = 2000.0, priority: int = 20) -> RuleSlot:
    return RuleSlot(
        rule_id="PROJ-103-spacing-sprinkler",
        rule_topic="스프링클러 간격 (시방서)",
        equipment_category="sprinkler",
        candidate_type="spacing",
        measure_type="distance",
        unit="mm",
        comparator="lte",
        threshold=threshold,
        condition_text="",
        source_type="project_spec",
        priority=priority,
    )


def test_spacing_observed_project_spec_slot_hard_candidate():
    """nearest=2200, project_spec threshold=2000 → parser 2300 기준엔 정상이지만 hard candidate 생성."""
    slot = _make_project_spec_slot(threshold=2000.0, priority=20)
    signal = _make_spacing_observed_signal(2200.0)
    gen = CandidateGenerator(rule_slots=[slot])
    candidates = gen.generate([signal])

    assert len(candidates) == 1
    c = candidates[0]
    assert c.candidate_strength == "hard"
    assert c.numeric_violation is True
    assert c.severity_hint == "CRITICAL"


def test_spacing_observed_not_violated_no_candidate():
    """nearest=1900, project_spec threshold=2000 → 위반 아님 → candidate 없음."""
    slot = _make_project_spec_slot(threshold=2000.0)
    signal = _make_spacing_observed_signal(1900.0)
    gen = CandidateGenerator(rule_slots=[slot])
    candidates = gen.generate([signal])

    assert candidates == []


def test_spacing_observed_higher_priority_slot_wins():
    """NFSC priority=10, project_spec priority=20 → project_spec threshold(2000mm) 적용."""
    nfsc_slot = _make_sprinkler_slot(threshold=2300.0)   # priority=10
    proj_slot  = _make_project_spec_slot(threshold=2000.0, priority=20)
    signal = _make_spacing_observed_signal(2200.0)
    gen = CandidateGenerator(rule_slots=[nfsc_slot, proj_slot])
    candidates = gen.generate([signal])

    assert len(candidates) == 1
    assert candidates[0].applied_threshold == 2000.0
    assert candidates[0].applied_source_type == "project_spec"


def test_spacing_observed_no_slot_no_candidate():
    """RuleSlot 없는 카테고리 → candidate 없음 (정책 B)."""
    signal = _make_spacing_observed_signal(5000.0, cat="pump")
    gen = CandidateGenerator(rule_slots=[])
    candidates = gen.generate([signal])

    assert candidates == []


def test_candidate_item_stores_applied_rule_slot_fields():
    """hard candidate에 rule_id, applied_threshold, applied_source_type 등 RuleSlot 정보가 저장된다."""
    slot = _make_project_spec_slot(threshold=2000.0, priority=20)
    signal = _make_spacing_observed_signal(2200.0)
    gen = CandidateGenerator(rule_slots=[slot])
    c = gen.generate([signal])[0]

    assert c.rule_id == "PROJ-103-spacing-sprinkler"
    assert c.rule_topic == "스프링클러 간격 (시방서)"
    assert c.applied_threshold == 2000.0
    assert c.applied_unit == "mm"
    assert c.applied_comparator == "lte"
    assert c.applied_source_type == "project_spec"
    assert c.applied_priority == 20


def test_spacing_exceeded_backward_compat_no_slot_soft():
    """spacing_exceeded + RuleSlot 없음 → soft candidate 유지. rule_id/applied_threshold는 기본값."""
    signal = _make_signal(2800.0, cat="pump")
    gen = CandidateGenerator(rule_slots=[])
    candidates = gen.generate([signal])

    assert len(candidates) == 1
    c = candidates[0]
    assert c.candidate_strength == "soft"
    assert c.numeric_violation is False
    assert c.rule_id == ""
    assert c.applied_threshold is None


def test_spacing_observed_bad_string_observed_value():
    """observed_value가 숫자로 변환 불가능한 문자열이면 candidate를 생성하지 않는다."""
    slot = _make_project_spec_slot(threshold=2000.0)
    signal = SignalItem(
        equipment_id="A1", fire_category="sprinkler",
        signal_type="spacing_observed", observed_value="not-a-number",
        threshold=None,
    )
    gen = CandidateGenerator(rule_slots=[slot])
    candidates = gen.generate([signal])
    assert candidates == []


def test_spacing_observed_zero_distance_no_candidate():
    """observed_value=0.0이면 candidate를 생성하지 않는다."""
    slot = _make_project_spec_slot(threshold=2000.0)
    signal = _make_spacing_observed_signal(0.0)
    gen = CandidateGenerator(rule_slots=[slot])
    candidates = gen.generate([signal])
    assert candidates == []
