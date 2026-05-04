"""Fire ActionAgent 단위 테스트 — _extract_layer_change() 및 analyze_and_fix() LAYER 분기."""
from __future__ import annotations

import pytest

from backend.services.agents.fire.sub.action import _extract_layer_change


# ─── _extract_layer_change 단위 테스트 ────────────────────────────────────────

def test_extract_layer_change_explicit():
    """Phase 1: '레이어를 X로' 패턴."""
    assert _extract_layer_change("레이어를 F-SP로 바꿔줘") == "F-SP"


def test_extract_layer_change_no_particle():
    """Phase 1: '레이어 X로' 조사 없는 형태도 추출한다."""
    assert _extract_layer_change("레이어 F-SP로 바꿔줘") == "F-SP"


def test_extract_layer_change_hyphen():
    """Phase 1: 하이픈 포함 레이어명(F-PIPE-1)도 추출한다."""
    assert _extract_layer_change("도면층을 F-PIPE-1로 변경") == "F-PIPE-1"


def test_extract_layer_change_reverse():
    """Phase 1: 'X 레이어로' 역순 패턴."""
    assert _extract_layer_change("F-SP 레이어로 변경") == "F-SP"


def test_extract_layer_change_fallback():
    """Phase 2: '레이어' 키워드 없는 'X로 바꿔줘' fallback."""
    assert _extract_layer_change("선택 객체 F-SP로 바꿔줘") == "F-SP"


def test_extract_layer_change_none_for_move():
    """이동 명령 → None (레이어명 없음)."""
    assert _extract_layer_change("위로 50 이동") is None


def test_extract_layer_change_none_no_verb():
    """'레이어 확인'처럼 방향/동사 없으면 None (false-positive 방지)."""
    assert _extract_layer_change("레이어 확인") is None


# ─── analyze_and_fix() 통합 테스트 ───────────────────────────────────────────

from unittest.mock import patch

from backend.services.agents.fire.sub.action import ActionAgent


@pytest.mark.asyncio
async def test_analyze_layer_with_selection():
    """active_ids 있고 레이어명 추출 → target_handles 포함 단일 auto_fix 반환, LLM 미호출."""
    agent = ActionAgent()
    context = {
        "user_request": "레이어 F-SP로 바꿔줘",
        "active_object_ids": {"A12", "B45", "C33"},
        "active_object_ids_ordered": ["A12", "B45", "C33"],
        "raw_layout_data": {},
        "mapping_table": {},
        "drawing_data": {},
    }
    parsed_elements = [
        {"handle": "A12", "type": "INSERT", "id": "A12"},
        {"handle": "B45", "type": "INSERT", "id": "B45"},
        {"handle": "C33", "type": "INSERT", "id": "C33"},
    ]
    with patch.object(agent.parser, "parse", return_value={"elements": parsed_elements}), \
         patch("backend.services.agents.fire.sub.action.generate_answer") as mock_llm:
        result = await agent.analyze_and_fix(context)
        mock_llm.assert_not_called()

    assert len(result["fixes"]) == 1
    af = result["fixes"][0]["auto_fix"]
    assert af["type"] == "LAYER"
    assert af["new_layer"] == "F-SP"
    assert af["target_handles"] == ["A12", "B45", "C33"]


@pytest.mark.asyncio
async def test_analyze_layer_no_selection():
    """active_ids 없고 '선택' 키워드 있으면 선택 안내 메시지 반환."""
    agent = ActionAgent()
    context = {
        "user_request": "선택된 객체 레이어 F-SP로 바꿔줘",
        "active_object_ids": set(),
        "active_object_ids_ordered": [],
        "raw_layout_data": {},
        "mapping_table": {},
        "drawing_data": {},
    }
    # parser가 요소를 반환해 if-not-selected 조기 반환을 우회한다.
    parsed_elements = [{"handle": "X1", "type": "INSERT", "id": "X1"}]
    with patch.object(agent.parser, "parse", return_value={"elements": parsed_elements}), \
         patch("backend.services.agents.fire.sub.action.generate_answer") as mock_llm:
        result = await agent.analyze_and_fix(context)
        mock_llm.assert_not_called()

    assert result["fixes"] == []
    assert "선택" in result["message"]


@pytest.mark.asyncio
async def test_analyze_move_unaffected():
    """MOVE 요청은 LAYER 분기를 통과하지 않고 MOVE auto_fix를 반환한다."""
    agent = ActionAgent()
    context = {
        "user_request": "위로 50 이동",
        "active_object_ids": {"A12"},
        "active_object_ids_ordered": ["A12"],
        "raw_layout_data": {},
        "mapping_table": {},
        "drawing_data": {},
    }
    parsed_elements = [{"handle": "A12", "type": "INSERT", "id": "A12"}]
    with patch.object(agent.parser, "parse", return_value={"elements": parsed_elements}), \
         patch("backend.services.agents.fire.sub.action.generate_answer") as mock_llm:
        result = await agent.analyze_and_fix(context)
        mock_llm.assert_not_called()

    assert result["fixes"][0]["auto_fix"]["type"] == "MOVE"
    assert "target_handles" not in result["fixes"][0]["auto_fix"]


@pytest.mark.asyncio
async def test_analyze_layer_ordered_fallback():
    """active_object_ids_ordered 없으면 sorted(active_ids) fallback — 결과는 결정적이어야 한다."""
    agent = ActionAgent()
    context = {
        "user_request": "레이어 F-SP로 바꿔줘",
        "active_object_ids": {"C33", "A12", "B45"},
        # active_object_ids_ordered 미제공 (fallback 경로 테스트)
        "raw_layout_data": {},
        "mapping_table": {},
        "drawing_data": {},
    }
    parsed_elements = [
        {"handle": "A12", "type": "INSERT", "id": "A12"},
        {"handle": "B45", "type": "INSERT", "id": "B45"},
        {"handle": "C33", "type": "INSERT", "id": "C33"},
    ]
    with patch.object(agent.parser, "parse", return_value={"elements": parsed_elements}), \
         patch("backend.services.agents.fire.sub.action.generate_answer") as mock_llm:
        result = await agent.analyze_and_fix(context)
        mock_llm.assert_not_called()

    af = result["fixes"][0]["auto_fix"]
    assert af["type"] == "LAYER"
    assert af["new_layer"] == "F-SP"
    # sorted() fallback → 알파벳 순 정렬로 결정적
    assert af["target_handles"] == sorted({"C33", "A12", "B45"})


@pytest.mark.asyncio
async def test_analyze_layer_with_empty_parsed_elements():
    """parser가 elements=[]를 반환해도 active_object_ids 있으면 target_handles fix를 반환한다."""
    agent = ActionAgent()
    context = {
        "user_request": "레이어 F-SP로 바꿔줘",
        "active_object_ids": {"A12", "B45"},
        "active_object_ids_ordered": ["A12", "B45"],
        "raw_layout_data": {},
        "mapping_table": {},
        "drawing_data": {},
    }
    with patch.object(agent.parser, "parse", return_value={"elements": []}), \
         patch("backend.services.agents.fire.sub.action.generate_answer") as mock_llm:
        result = await agent.analyze_and_fix(context)
        mock_llm.assert_not_called()

    assert len(result["fixes"]) == 1
    af = result["fixes"][0]["auto_fix"]
    assert af["type"] == "LAYER"
    assert af["new_layer"] == "F-SP"
    assert af["target_handles"] == ["A12", "B45"]


@pytest.mark.asyncio
async def test_analyze_layer_keyword_no_name_falls_through_to_llm():
    """레이어 키워드 있지만 레이어명 추출 불가 + active_ids 있음 → LLM 경로로 진행한다."""
    agent = ActionAgent()
    context = {
        "user_request": "레이어 확인해줘",
        "active_object_ids": {"A12"},
        "active_object_ids_ordered": ["A12"],
        "raw_layout_data": {},
        "mapping_table": {},
        "drawing_data": {},
        "retrieved_laws": [],
    }
    parsed_elements = [{"handle": "A12", "type": "INSERT", "id": "A12"}]
    with patch.object(agent.parser, "parse", return_value={"elements": parsed_elements}), \
         patch("backend.services.agents.fire.sub.action.generate_answer",
               return_value='{"fixes": [], "message": "확인 완료"}') as mock_llm:
        await agent.analyze_and_fix(context)
        mock_llm.assert_called_once()
