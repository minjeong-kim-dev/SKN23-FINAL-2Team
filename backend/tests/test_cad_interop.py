# backend/tests/test_cad_interop.py
"""cad_interop: drawing_id 있을 때 effective_s3_uri 검증."""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch


def _make_payload(drawing_id: str = "d1"):
    return {
        "session_id": "sess1",
        "action": "CAD_DATA_EXTRACTED",
        "payload": {
            "drawing_data": {
                "entities": [{"handle": "H1", "type": "LINE", "layer": "0"}],
                "layers": [{"name": "0"}],
                "entity_count": 1,
            },
            "org_id": "o1",
            "device_id": "dev1",
            "drawing_id": drawing_id,
        },
    }


@pytest.fixture
def mock_db():
    db = AsyncMock()
    db.execute = AsyncMock(
        return_value=MagicMock(
            mappings=MagicMock(return_value=MagicMock(first=MagicMock(return_value=None)))
        )
    )
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    return db


def test_drawing_id_uses_snapshot_path_not_legacy(mock_db):
    """drawing_id 있으면 cache_drawing_path가 snapshot URI를 받고 save_to_s3는 호출 안 된다."""
    from fastapi.testclient import TestClient
    from fastapi import FastAPI
    from backend.api.routers.cad_interop import router
    from backend.core.database import get_db
    from backend.services.cad_service import cad_service

    snap_uri = "s3://bucket/orgs/o1/drawings/d1/snapshots/snap_x/entities.json"

    mock_dss = AsyncMock()
    mock_dss.register_initial_snapshot = AsyncMock()

    _app = FastAPI()
    _app.include_router(router, prefix="/api/v1/cad")
    _app.dependency_overrides[get_db] = lambda: mock_db

    with patch.object(cad_service, "save_to_s3", new=AsyncMock(return_value="s3://bucket/legacy.json")) as mock_save, \
         patch.object(cad_service, "save_snapshot_to_s3", new=AsyncMock(return_value=snap_uri)), \
         patch.object(cad_service, "cache_drawing_path", new=AsyncMock()) as mock_cache, \
         patch.object(cad_service, "cache_focus_drawing", new=AsyncMock()), \
         patch.object(cad_service, "invalidate_derived_caches", new=AsyncMock()), \
         patch("backend.services.drawing_state_service.DrawingStateService", return_value=mock_dss), \
         patch("backend.core.redis_client.get_redis_client", return_value=AsyncMock()), \
         patch("backend.utils.s3_manager.S3Manager"), \
         patch("backend.core.socket_manager.manager") as mock_mgr, \
         patch("backend.services.cad_progress.emit_pipeline_step", new=AsyncMock(return_value=0.0)):

        mock_mgr.send_to_group = AsyncMock()
        client = TestClient(_app, raise_server_exceptions=False)
        resp = client.post("/api/v1/cad/analyze", json=_make_payload("d1"))

    assert resp.status_code == 200
    # save_to_s3는 호출되지 않아야 함
    mock_save.assert_not_called()
    # cache_drawing_path가 snap_uri로 호출됐는지 확인
    mock_cache.assert_called()
    call_args = mock_cache.call_args
    assert call_args.args[1] == snap_uri or call_args.kwargs.get("s3_path") == snap_uri


def test_no_drawing_id_uses_legacy_path(mock_db):
    """drawing_id 없으면 save_to_s3가 호출되고 그 URI가 cache_drawing_path에 전달된다."""
    from fastapi.testclient import TestClient
    from fastapi import FastAPI
    from backend.api.routers.cad_interop import router
    from backend.core.database import get_db
    from backend.services.cad_service import cad_service

    legacy_uri = "s3://bucket/raw/legacy/path.json"

    _app = FastAPI()
    _app.include_router(router, prefix="/api/v1/cad")
    _app.dependency_overrides[get_db] = lambda: mock_db

    with patch.object(cad_service, "save_to_s3", new=AsyncMock(return_value=legacy_uri)) as mock_save, \
         patch.object(cad_service, "save_snapshot_to_s3", new=AsyncMock(return_value="")) as mock_snap, \
         patch.object(cad_service, "cache_drawing_path", new=AsyncMock()) as mock_cache, \
         patch.object(cad_service, "cache_focus_drawing", new=AsyncMock()), \
         patch.object(cad_service, "invalidate_derived_caches", new=AsyncMock()), \
         patch("backend.core.socket_manager.manager") as mock_mgr, \
         patch("backend.services.cad_progress.emit_pipeline_step", new=AsyncMock(return_value=0.0)):

        mock_mgr.send_to_group = AsyncMock()
        client = TestClient(_app, raise_server_exceptions=False)
        payload = _make_payload("")
        payload["payload"].pop("drawing_id", None)
        resp = client.post("/api/v1/cad/analyze", json=payload)

    assert resp.status_code == 200
    mock_save.assert_called()
    mock_snap.assert_not_called()
    call_args = mock_cache.call_args
    assert call_args.args[1] == legacy_uri or call_args.kwargs.get("s3_path") == legacy_uri
