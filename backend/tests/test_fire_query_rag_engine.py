"""QueryRagEngine 순수 함수 단위 테스트. DB / embedding 호출 없음."""
from __future__ import annotations

import asyncio
import types
import pytest

from backend.services.agents.fire.query_rag_engine import QueryRagEngine


def _engine() -> QueryRagEngine:
    return QueryRagEngine(db=None)  # type: ignore[arg-type]


# ─── _build_queries ───────────────────────────────────────────────────────────

def test_main_query_is_first():
    qs = _engine()._build_queries("스프링클러 설치 간격 기준")
    assert qs[0] == "스프링클러 설치 간격 기준"


def test_equipment_templates_before_static_suffixes():
    """sprinkler 매칭 → equipment template이 static suffix보다 앞."""
    qs = _engine()._build_queries("스프링클러 설치 간격 기준")
    equip_idx  = next((i for i, q in enumerate(qs) if q == "스프링클러 설치 기준 NFSC"), -1)
    static_idx = next((i for i, q in enumerate(qs) if q.endswith("소방시설 설치 기준")), -1)
    assert equip_idx != -1, "equipment template query not generated"
    assert static_idx != -1, "static suffix query not generated"
    assert equip_idx < static_idx


def test_case_insensitive_spk_matches_sprinkler():
    qs = _engine()._build_queries("SPK 기준 알려줘")
    assert any("스프링클러" in q for q in qs)


def test_no_equipment_generates_static_only():
    """설비명 없으면 equipment template 없음, static expansion만."""
    qs = _engine()._build_queries("소방법 알려줘")
    assert not any(
        any(label in q for label in ["스프링클러 설치 기준", "감지기 설치 기준", "소화전 설치 기준"])
        for q in qs
    )
    assert any("NFSC" in q for q in qs)


def test_max_two_equipment_used():
    """설비 3개 이상 매칭 → 최대 2개 설비 템플릿만 생성."""
    qs = _engine()._build_queries("스프링클러 감지기 소화전 기준")
    labels_used = {
        label
        for q in qs
        for label in ["스프링클러", "감지기", "소화전"]
        if f"{label} 설치 기준 NFSC" in q
    }
    assert len(labels_used) <= 2


def test_max_six_queries():
    qs = _engine()._build_queries("스프링클러 감지기 소화전 기준 알려줘")
    assert len(qs) <= 6


def test_no_duplicate_queries():
    qs = _engine()._build_queries("스프링클러 설치 기준")
    assert len(qs) == len(set(qs))


# ─── _resolve_domains ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("domain,expected", [
    ("fire",  ["fire", "소방"]),
    ("소방",  ["fire", "소방"]),
    ("건축",  ["건축", "fire", "소방"]),
])
def test_resolve_domains(domain, expected):
    assert _engine()._resolve_domains(domain) == expected


# ─── _merge ───────────────────────────────────────────────────────────────────

def _chunk(cls_name: str, doc_id, chunk_idx: int):
    """테스트용 가짜 chunk 객체."""
    klass = type(cls_name, (), {})
    obj = klass()
    obj.document_id     = doc_id if cls_name == "DocumentChunk" else None
    obj.temp_document_id = doc_id if cls_name == "TempDocumentChunk" else None
    obj.chunk_index     = chunk_idx
    return obj


def test_merge_deduplicates_same_permanent_chunk():
    c1 = _chunk("DocumentChunk", 1, 0)
    c2 = _chunk("DocumentChunk", 1, 0)  # 동일 key
    assert len(QueryRagEngine._merge([[c1], [c2]])) == 1


def test_merge_keeps_permanent_and_temp_with_same_ids():
    """permanent와 temp가 같은 doc_id, chunk_index여도 별개로 유지."""
    c_perm = _chunk("DocumentChunk",    1, 0)
    c_temp = _chunk("TempDocumentChunk", 1, 0)
    assert len(QueryRagEngine._merge([[c_perm], [c_temp]])) == 2


def test_merge_includes_none_doc_id_always():
    """doc_id=None → 중복 판단 불가 → 모두 포함."""
    c1 = _chunk("DocumentChunk", None, 0)
    c2 = _chunk("DocumentChunk", None, 0)
    assert len(QueryRagEngine._merge([[c1], [c2]])) == 2


def test_merge_deduplicates_same_doc_id_with_none_chunk_idx():
    """doc_id 있고 chunk_idx=None인 동일 chunk → dedup됨."""
    c1 = _chunk("DocumentChunk", 42, None)
    c2 = _chunk("DocumentChunk", 42, None)
    assert len(QueryRagEngine._merge([[c1], [c2]])) == 1


# ─── QueryAgent 하위 호환 ─────────────────────────────────────────────────────

import types as _types

from backend.services.agents.fire.sub.query import QueryAgent


def test_query_agent_forwards_domain_and_limit():
    """execute()가 domain, final_limit=max(limit,6), permanent_category를 retrieve()로 전달."""
    captured: dict = {}

    async def fake_retrieve(**kwargs):
        captured.update(kwargs)
        return []

    agent = QueryAgent(db=None)  # type: ignore[arg-type]
    agent._rag = _types.SimpleNamespace(retrieve=fake_retrieve)

    asyncio.run(agent.execute(
        query="스프링클러 기준",
        domain="건축",
        limit=3,
        permanent_category="nfsc",
    ))

    assert captured["domain"] == "건축"
    assert captured["final_limit"] == max(3, 6)
    assert captured["permanent_category"] == "nfsc"
    assert captured["main_query"] == "스프링클러 기준"


def test_query_agent_returns_list_dict_schema():
    """execute() 반환값이 list[dict]이고 기존 schema 키 포함."""
    fake_result = [{
        "source": "permanent", "id": 1, "document_id": 10,
        "chunk_index": 0, "content": "내용", "domain": "fire",
        "category": None, "doc_name": "NFSC", "section_id": "3.1",
    }]

    async def fake_retrieve(**_):
        return fake_result

    agent = QueryAgent(db=None)  # type: ignore[arg-type]
    agent._rag = _types.SimpleNamespace(retrieve=fake_retrieve)
    result = asyncio.run(agent.execute("스프링클러 기준"))
    assert result == fake_result
    required_keys = {"source", "document_id", "chunk_index", "content", "domain", "category", "doc_name", "section_id"}
    assert required_keys.issubset(result[0].keys())


def test_query_agent_empty_returns_empty_list():
    """retrieve()가 [] 반환하면 execute()도 []."""
    async def fake_retrieve(**_):
        return []

    agent = QueryAgent(db=None)  # type: ignore[arg-type]
    agent._rag = _types.SimpleNamespace(retrieve=fake_retrieve)
    assert asyncio.run(agent.execute("소방법")) == []
