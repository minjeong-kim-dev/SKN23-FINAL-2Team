"""QueryBuilder 단위 테스트."""
from __future__ import annotations

from backend.services.agents.fire.sub.signal_extractor import SignalItem
from backend.services.agents.fire.sub.candidate_generator import CandidateItem
from backend.services.agents.fire.sub.query_builder import QueryBuilder


def _make_candidate(equipment_category: str, candidate_type: str, enabled: bool = True) -> CandidateItem:
    signal = SignalItem(
        equipment_id="X1", fire_category=equipment_category,
        signal_type="spacing_exceeded", observed_value=2800.0, threshold=2300.0,
    )
    return CandidateItem(
        candidate_id=f"{candidate_type}-{equipment_category}-X1",
        candidate_type=candidate_type,
        equipment_category=equipment_category,
        evidence=signal,
        enabled=enabled,
    )


def test_spacing_sprinkler_returns_known_queries():
    c = _make_candidate("sprinkler", "spacing")
    queries = QueryBuilder().build_queries([c])
    assert any("스프링클러" in q and "간격" in q for q in queries)
    assert len(queries) >= 2


def test_disabled_candidate_not_queried():
    c = _make_candidate("sprinkler", "spacing", enabled=False)
    queries = QueryBuilder().build_queries([c])
    assert queries == []


def test_unknown_pair_returns_empty():
    c = _make_candidate("pump", "voltage")
    queries = QueryBuilder().build_queries([c])
    assert queries == []


def test_deduplication():
    c1 = _make_candidate("sprinkler", "spacing")
    c2 = _make_candidate("sprinkler", "spacing")
    queries = QueryBuilder().build_queries([c1, c2])
    assert len(queries) == len(set(queries))


def test_multiple_categories_combined():
    c1 = _make_candidate("sprinkler", "spacing")
    c2 = _make_candidate("detector", "spacing")
    queries = QueryBuilder().build_queries([c1, c2])
    assert any("스프링클러" in q for q in queries)
    assert any("감지기" in q for q in queries)


def test_fill_candidate_queries_populates_rag_queries():
    c = _make_candidate("sprinkler", "spacing")
    assert c.rag_queries == []
    QueryBuilder().fill_candidate_queries([c])
    assert len(c.rag_queries) >= 2
    assert any("스프링클러" in q for q in c.rag_queries)


def test_fill_candidate_queries_skips_disabled():
    c = _make_candidate("sprinkler", "spacing", enabled=False)
    QueryBuilder().fill_candidate_queries([c])
    assert c.rag_queries == []


def test_include_default_queries_false_strips_fire_sub_queries():
    from backend.services.agents.fire.rag_engine import FireRagEngine, FIRE_SUB_QUERIES
    engine = FireRagEngine.__new__(FireRagEngine)
    result = engine._build_queries("main", ["extra"], False)
    assert result == ["main", "extra"]
    for q in FIRE_SUB_QUERIES:
        assert q not in result
