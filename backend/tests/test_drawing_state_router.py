# backend/tests/test_drawing_state_router.py
"""drawing_state_router 엔드포인트 smoke test."""
from unittest.mock import AsyncMock
import pytest
from fastapi.testclient import TestClient
from fastapi import FastAPI

from backend.api.routers.drawing_state_router import router, get_drawing_state_service
from backend.services.drawing_state_service import (
    DirtyBatchResult, DrawingState, PresignResult, ResyncStartResult,
)

app = FastAPI()
app.include_router(router, prefix="/api/v1/cad/drawings")
client = TestClient(app)


def _mock_state():
    return DrawingState(
        drawing_id="d1", status="LATEST", change_mode="NONE",
        dirty_count=0, delta_count=0, delta_size=0,
        current_snapshot_id="snap_abc", current_snapshot_path="s3://bucket/snap.json",
        latest_delta_path=None, pending_after_resync=False,
        can_review_stale_snapshot=False, last_updated_at="2026-05-04T00:00:00Z",
        last_error=None,
    )


def test_get_state_returns_200():
    svc = AsyncMock()
    svc.get_state = AsyncMock(return_value=_mock_state())
    app.dependency_overrides[get_drawing_state_service] = lambda: svc
    try:
        resp = client.get("/api/v1/cad/drawings/d1/state")
    finally:
        app.dependency_overrides.clear()
    assert resp.status_code == 200
    assert resp.json()["drawing_id"] == "d1"


def test_dirty_bulk_returns_200():
    svc = AsyncMock()
    svc.apply_dirty_batch = AsyncMock(return_value=DirtyBatchResult(
        status="accepted", next_mode="INCREMENTAL",
        dirty_count=2, threshold=500, requires_upload="delta",
        reason=None, current_snapshot_id="snap_abc",
        current_snapshot_path="s3://bucket/snap.json",
    ))
    app.dependency_overrides[get_drawing_state_service] = lambda: svc
    try:
        resp = client.post("/api/v1/cad/drawings/d1/dirty/bulk", json={
            "session_id": "s1", "org_id": "o1",
            "modified": ["h1"], "appended": [], "erased": [],
            "layer_added": [], "layer_deleted": [],
        })
    finally:
        app.dependency_overrides.clear()
    assert resp.status_code == 200
    assert resp.json()["next_mode"] == "INCREMENTAL"


def test_resync_start_returns_token():
    svc = AsyncMock()
    svc.start_resync = AsyncMock(return_value=ResyncStartResult(
        acquired=True, resync_token="tok-123"
    ))
    app.dependency_overrides[get_drawing_state_service] = lambda: svc
    try:
        resp = client.post("/api/v1/cad/drawings/d1/resync/start")
    finally:
        app.dependency_overrides.clear()
    assert resp.status_code == 200
    assert resp.json()["resync_token"] == "tok-123"


def test_snapshot_commit_key_mismatch_returns_400():
    svc = AsyncMock()
    svc.commit_snapshot = AsyncMock(side_effect=ValueError("s3_key mismatch: expected X, got Y"))
    app.dependency_overrides[get_drawing_state_service] = lambda: svc
    try:
        resp = client.post("/api/v1/cad/drawings/d1/snapshots/commit", json={
            "snapshot_id": "snap_abc",
            "s3_key":       "orgs/WRONG/path.json",
            "s3_uri":       "s3://bucket/orgs/WRONG/path.json",
            "entity_count": 1,
            "revision_hash": "abcd1234",
            "org_id":       "o1",
        })
    finally:
        app.dependency_overrides.clear()
    assert resp.status_code == 400
    assert "mismatch" in resp.json()["detail"]


def test_delta_commit_key_mismatch_returns_400():
    svc = AsyncMock()
    svc.commit_delta = AsyncMock(side_effect=ValueError("s3_key mismatch: expected X, got Y"))
    app.dependency_overrides[get_drawing_state_service] = lambda: svc
    try:
        resp = client.post("/api/v1/cad/drawings/d1/deltas/commit", json={
            "delta_id":         "delta_x",
            "s3_key":           "orgs/WRONG/path.json",
            "s3_uri":           "s3://bucket/orgs/WRONG/path.json",
            "delta_size":       1024,
            "base_snapshot_id": "snap_abc",
            "org_id":           "o1",
        })
    finally:
        app.dependency_overrides.clear()
    assert resp.status_code == 400
    assert "mismatch" in resp.json()["detail"]
