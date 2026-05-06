# backend/tests/test_agent_api_drawing.py
"""agent_api: _load_drawing_for_review helper 단위 테스트."""
from unittest.mock import AsyncMock, patch
import pytest

from backend.services.drawing_state_service import DrawingState


def _make_state(**kwargs):
    defaults = dict(
        drawing_id="d1", status="LATEST", change_mode="INCREMENTAL_READY",
        dirty_count=0, delta_count=2, delta_size=1024,
        current_snapshot_id="snap_abc",
        current_snapshot_path="s3://bucket/snap.json",
        latest_delta_path=None, pending_after_resync=False,
        can_review_stale_snapshot=False,
        last_updated_at="2026-05-04T00:00:00Z", last_error=None,
    )
    defaults.update(kwargs)
    return DrawingState(**defaults)


@pytest.mark.asyncio
async def test_load_drawing_returns_merged_when_delta_exists():
    """delta_count > 0이면 load_merged_drawing이 호출된다."""
    merged = {"entities": [{"handle": "H1"}], "layers": []}
    mock_dss = AsyncMock()
    mock_dss.get_state = AsyncMock(return_value=_make_state(delta_count=2))
    mock_dss.load_merged_drawing = AsyncMock(return_value=merged)

    with patch("backend.api.routers.agent_api.DrawingStateService", return_value=mock_dss), \
         patch("backend.api.routers.agent_api.get_redis_client", return_value=AsyncMock()), \
         patch("backend.api.routers.agent_api._S3Manager"):
        from backend.api.routers.agent_api import _load_drawing_for_review
        data, blocked = await _load_drawing_for_review("d1", "sess1")

    assert data == merged
    assert blocked is False
    mock_dss.load_merged_drawing.assert_awaited_once_with("d1")


@pytest.mark.asyncio
async def test_load_drawing_returns_snapshot_when_no_delta():
    """delta_count == 0이면 S3에서 snapshot을 로드한다."""
    snap_data = {"entities": [], "layers": []}
    mock_dss = AsyncMock()
    mock_dss.get_state = AsyncMock(return_value=_make_state(delta_count=0))

    mock_s3 = AsyncMock()
    mock_s3.load_json = AsyncMock(return_value=snap_data)

    with patch("backend.api.routers.agent_api.DrawingStateService", return_value=mock_dss), \
         patch("backend.api.routers.agent_api.get_redis_client", return_value=AsyncMock()), \
         patch("backend.api.routers.agent_api._S3Manager", return_value=mock_s3):
        from backend.api.routers.agent_api import _load_drawing_for_review
        data, blocked = await _load_drawing_for_review("d1", "sess1")

    assert data == snap_data
    assert blocked is False
    mock_s3.load_json.assert_awaited_once_with("s3://bucket/snap.json")


@pytest.mark.asyncio
async def test_load_drawing_blocked_on_full_resync_running():
    """change_mode=FULL_RESYNC_RUNNING이면 is_blocked=True."""
    mock_dss = AsyncMock()
    mock_dss.get_state = AsyncMock(
        return_value=_make_state(change_mode="FULL_RESYNC_RUNNING")
    )

    with patch("backend.api.routers.agent_api.DrawingStateService", return_value=mock_dss), \
         patch("backend.api.routers.agent_api.get_redis_client", return_value=AsyncMock()), \
         patch("backend.api.routers.agent_api._S3Manager"):
        from backend.api.routers.agent_api import _load_drawing_for_review
        data, blocked = await _load_drawing_for_review("d1", "sess1")

    assert blocked is True
    assert data is None


@pytest.mark.asyncio
async def test_load_drawing_blocked_on_full_resync_pending():
    """change_mode=FULL_RESYNC_PENDING이면 is_blocked=True."""
    mock_dss = AsyncMock()
    mock_dss.get_state = AsyncMock(
        return_value=_make_state(change_mode="FULL_RESYNC_PENDING")
    )

    with patch("backend.api.routers.agent_api.DrawingStateService", return_value=mock_dss), \
         patch("backend.api.routers.agent_api.get_redis_client", return_value=AsyncMock()), \
         patch("backend.api.routers.agent_api._S3Manager"):
        from backend.api.routers.agent_api import _load_drawing_for_review
        data, blocked = await _load_drawing_for_review("d1", "sess1")

    assert blocked is True
    assert data is None


@pytest.mark.asyncio
async def test_load_drawing_blocked_on_incremental_pending():
    """change_mode=INCREMENTAL_PENDING이면 delta commit 전 snapshot 단독 검토를 막는다."""
    mock_dss = AsyncMock()
    mock_dss.get_state = AsyncMock(
        return_value=_make_state(change_mode="INCREMENTAL_PENDING", delta_count=0)
    )

    with patch("backend.api.routers.agent_api.DrawingStateService", return_value=mock_dss), \
         patch("backend.api.routers.agent_api.get_redis_client", return_value=AsyncMock()), \
         patch("backend.api.routers.agent_api._S3Manager"):
        from backend.api.routers.agent_api import _load_drawing_for_review
        data, blocked = await _load_drawing_for_review("d1", "sess1")

    assert blocked is True
    assert data is None


@pytest.mark.asyncio
async def test_load_drawing_blocked_on_dirty_pending_handles():
    """status=DIRTY이고 dirty_count가 남아 있으면 기존 snapshot 단독 검토를 막는다."""
    mock_dss = AsyncMock()
    mock_dss.get_state = AsyncMock(
        return_value=_make_state(status="DIRTY", change_mode="NONE", dirty_count=6, delta_count=0)
    )

    with patch("backend.api.routers.agent_api.DrawingStateService", return_value=mock_dss), \
         patch("backend.api.routers.agent_api.get_redis_client", return_value=AsyncMock()), \
         patch("backend.api.routers.agent_api._S3Manager"):
        from backend.api.routers.agent_api import _load_drawing_for_review
        data, blocked = await _load_drawing_for_review("d1", "sess1")

    assert blocked is True
    assert data is None
