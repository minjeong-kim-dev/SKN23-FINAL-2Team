"""target_handles가 agent_api pipeline을 통과해도 보존되는지 확인."""
from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, patch


def test_resolve_autofix_preserves_target_handles():
    """_resolve_autofix_for_cad()가 target_handles를 그대로 전달한다."""
    with patch("backend.api.routers.agent_api.get_redis_client", return_value=AsyncMock()), \
         patch("backend.api.routers.agent_api._S3Manager"):
        from backend.api.routers.agent_api import _resolve_autofix_for_cad

    proposed = {
        "type": "LAYER",
        "new_layer": "F-SP",
        "target_handles": ["A12", "B45", "C33"],
    }
    result = _resolve_autofix_for_cad("LAYER", proposed)

    assert result is not None
    assert result["type"] == "LAYER"
    assert result["new_layer"] == "F-SP"
    assert result["target_handles"] == ["A12", "B45", "C33"]


def test_pending_from_action_preserves_target_handles():
    """_pending_from_action_fixes()가 proposed_fix.target_handles를 그대로 유지한다."""
    from backend.services.graph.nodes.fire_review_node import _pending_from_action_fixes

    fixes = [{
        "handle": "A12",
        "action": "LAYER",
        "reason": "사용자 레이어 변경 요청",
        "auto_fix": {
            "type": "LAYER",
            "new_layer": "F-SP",
            "target_handles": ["A12", "B45", "C33"],
        },
    }]
    result = _pending_from_action_fixes(fixes)

    assert len(result) == 1
    assert result[0]["proposed_fix"]["target_handles"] == ["A12", "B45", "C33"]
    assert result[0]["proposed_fix"]["new_layer"] == "F-SP"
