"""Intent 분류 단위 테스트.

_classify_intent()    — LLM fast-path 문장 또는 monkeypatch 사용.
_should_override_answer_to_review() — 순수 동기 함수, LLM 없음.
_format_state()       — 직접 주입으로 0건 메시지 검증.
"""
from __future__ import annotations

import asyncio
import pytest

from backend.services.graph.nodes.fire_review_node import (
    _classify_intent,
    _should_override_answer_to_review,
    _format_state,
)


# ─── _classify_intent fast-path (LLM 호출 없음) ─────────────────────────────

def test_review_keyword_triggers_review():
    """'검토' fast-path → review."""
    assert asyncio.run(_classify_intent("이 도면 검토해줘")) == "review"


def test_action_keyword_triggers_action():
    """'수정' fast-path → action."""
    assert asyncio.run(_classify_intent("수정해줘")) == "action"


def test_criteria_with_answer_keyword_returns_answer():
    """'기준이 뭐야?' — '뭐야' answer fast-path에 걸려 answer (LLM 없음)."""
    assert asyncio.run(_classify_intent("스프링클러 설치 기준이 뭐야?")) == "answer"


def test_law_with_description_keyword_returns_answer():
    """'설명' answer fast-path → answer (LLM 없음)."""
    assert asyncio.run(_classify_intent("소방법 설명해줘")) == "answer"


def test_criteria_alone_uses_llm_returns_answer(monkeypatch):
    """fast-path 미해당 → LLM monkeypatch → answer."""
    import backend.services.llm_service as llm_service

    async def _fake(**_):
        return {"intent": "answer"}

    monkeypatch.setattr(llm_service, "generate_answer", _fake)
    assert asyncio.run(_classify_intent("감지기 설치 간격 기준 알려줘")) == "answer"


# ─── _should_override_answer_to_review ───────────────────────────────────────

@pytest.mark.parametrize("msg,has_drawing,expected", [
    ("법규 알려줘",                               True,  False),
    ("기준 설명해줘",                              True,  False),
    ("기준에 맞는지 확인해줘",                     True,  False),  # 도면 참조 없음
    ("이 도면이 기준에 맞는지 확인해줘",           True,  True),   # "이 도면" 매칭
    ("도면에서 위반 여부 봐줘",                    True,  True),
    ("이 도면 검토해줘",                           True,  True),
    ("도면에서 찾아줘",                            True,  True),
    ("검토해줘",                                   False, False),  # 도면 없음
    ("법규 알려줘",                               False, False),
])
def test_should_override_answer_to_review(msg, has_drawing, expected):
    assert _should_override_answer_to_review(msg, has_drawing) is expected


# ─── 0건 안전 메시지 ──────────────────────────────────────────────────────────

def test_query_empty_result_returns_not_found_message():
    """RAG 결과 0건 시 '근거 문서를 찾지 못했습니다' 안내 메시지."""
    state = {"retrieved_laws": []}
    result = asyncio.run(_format_state(state, [{"agent": "query", "result": []}]))
    assert "근거 문서를 찾지 못했습니다" in result["assistant_response"]
    assert result["response_meta"]["used_rag"] is False


def test_query_empty_result_does_not_use_llm_knowledge():
    """0건 시 final_message가 비어있지 않고 안내 문구만 담는다."""
    state = {"retrieved_laws": []}
    result = asyncio.run(_format_state(state, [{"agent": "query", "result": []}]))
    msg = result["assistant_response"]
    assert msg  # 비어있지 않음
    assert "NFSC" not in msg or "찾지 못했" in msg  # LLM 일반지식 없음


def test_layer_keyword_triggers_action():
    """'레이어' fast-path → action (추가 키워드, 단독 격리)."""
    assert asyncio.run(_classify_intent("F-SP 레이어로 설정")) == "action"


def test_drawing_layer_keyword_triggers_action():
    """'도면층' fast-path → action (추가 키워드)."""
    assert asyncio.run(_classify_intent("도면층을 바꿔줘")) == "action"


def test_bakkwo_keyword_triggers_action():
    """'바꿔' fast-path → action (추가 키워드)."""
    assert asyncio.run(_classify_intent("선택된 거 F-SP로 바꿔줘")) == "action"
