# backend/tests/test_drawing_state_service.py
"""DrawingStateService 단위 테스트."""
import asyncio
from dataclasses import dataclass
from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from backend.services.drawing_state_service import (
    DrawingStateService,
    DirtyBatchIn,
    DirtyBatchResult,
    DrawingState,
    PresignResult,
    ResyncStartResult,
    ChangedHandles,
    DIRTY_THRESHOLD,
    DELTA_COUNT_THRESHOLD,
    DELTA_SIZE_THRESHOLD,
)


def test_dirty_batch_in_defaults():
    b = DirtyBatchIn(session_id="s1", org_id="o1")
    assert b.modified == []
    assert b.appended == []
    assert b.erased == []
    assert b.layer_added == []
    assert b.layer_deleted == []


def test_resync_start_result_fields():
    r = ResyncStartResult(acquired=True, resync_token="tok-123")
    assert r.acquired is True
    assert r.resync_token == "tok-123"


def test_presign_result_fields():
    p = PresignResult(
        resource_id="snap_abc",
        s3_key="orgs/o1/drawings/d1/snapshots/snap_abc/entities.json",
        s3_uri="s3://bucket/orgs/o1/drawings/d1/snapshots/snap_abc/entities.json",
        upload_url="https://s3.example.com/upload",
        expires_in=900,
    )
    assert p.resource_id == "snap_abc"
    assert p.s3_uri.startswith("s3://")


def test_thresholds_from_env():
    assert DIRTY_THRESHOLD == 500
    assert DELTA_COUNT_THRESHOLD == 10
    assert DELTA_SIZE_THRESHOLD == 10 * 1024 * 1024


def _make_service(redis_mock=None, s3_mock=None):
    svc = DrawingStateService.__new__(DrawingStateService)
    svc._redis = redis_mock or AsyncMock()
    svc._s3    = s3_mock    or AsyncMock()
    return svc


def test_decide_next_mode_incremental():
    svc = _make_service()
    mode, reason = svc._decide_next_mode(dirty_count=10, delta_count=2, delta_size=1024)
    assert mode == "INCREMENTAL"
    assert reason is None


def test_decide_next_mode_dirty_threshold():
    svc = _make_service()
    mode, reason = svc._decide_next_mode(dirty_count=501, delta_count=0, delta_size=0)
    assert mode == "FULL_RESYNC"
    assert reason == "DIRTY_THRESHOLD_EXCEEDED"


def test_decide_next_mode_delta_count():
    svc = _make_service()
    mode, reason = svc._decide_next_mode(dirty_count=1, delta_count=10, delta_size=0)
    assert mode == "FULL_RESYNC"
    assert reason == "DELTA_COUNT_EXCEEDED"


def test_decide_next_mode_delta_size():
    svc = _make_service()
    over = 10 * 1024 * 1024
    mode, reason = svc._decide_next_mode(dirty_count=1, delta_count=1, delta_size=over)
    assert mode == "FULL_RESYNC"
    assert reason == "DELTA_SIZE_EXCEEDED"


def test_compute_dirty_count():
    redis_mock = AsyncMock()
    redis_mock.scard = AsyncMock(side_effect=[3, 2, 1, 0, 1])  # mod, app, era, layAdd, layDel
    svc = _make_service(redis_mock)
    count = asyncio.run(svc._compute_dirty_count("drawing-abc"))
    assert count == 7


def test_apply_dirty_batch_wait_when_locked():
    redis_mock = AsyncMock()
    redis_mock.exists = AsyncMock(return_value=1)  # lock exists
    redis_mock.set    = AsyncMock(return_value=True)
    svc = _make_service(redis_mock)
    batch = DirtyBatchIn(session_id="s1", org_id="o1", modified=["h1"])
    result = asyncio.run(svc.apply_dirty_batch("drawing-abc", batch))
    assert result.status   == "deferred"
    assert result.next_mode == "WAIT"
    assert result.reason   == "FULL_RESYNC_RUNNING"


def test_apply_dirty_batch_incremental():
    redis_mock = AsyncMock()
    redis_mock.exists = AsyncMock(return_value=0)     # no lock
    redis_mock.sadd   = AsyncMock(return_value=1)
    redis_mock.expire = AsyncMock(return_value=1)
    redis_mock.scard  = AsyncMock(side_effect=[2, 0, 0, 0, 0])  # dirty=2
    # snapshot 값 제공 (None이면 Task 1 이후 FULL_RESYNC로 바뀜)
    redis_mock.get    = AsyncMock(side_effect=["0", "0", "snap_abc", "s3://bucket/snap.json"])
    redis_mock.delete = AsyncMock(return_value=1)
    redis_mock.set    = AsyncMock(return_value=True)
    svc = _make_service(redis_mock)
    batch = DirtyBatchIn(session_id="s1", org_id="o1", modified=["h1", "h2"])
    result = asyncio.run(svc.apply_dirty_batch("drawing-abc", batch))
    assert result.status    == "accepted"
    assert result.next_mode == "INCREMENTAL"
    assert result.dirty_count == 2


def test_apply_dirty_batch_no_snapshot_returns_full_resync():
    redis_mock = AsyncMock()
    redis_mock.exists = AsyncMock(return_value=0)
    redis_mock.sadd   = AsyncMock(return_value=1)
    redis_mock.expire = AsyncMock(return_value=1)
    redis_mock.scard  = AsyncMock(side_effect=[2, 0, 0, 0, 0])
    redis_mock.get    = AsyncMock(side_effect=["0", "0", None, None])  # snapshotId=None
    redis_mock.delete = AsyncMock(return_value=1)
    redis_mock.set    = AsyncMock(return_value=True)
    pipe_mock = AsyncMock()
    pipe_mock.set     = MagicMock()
    pipe_mock.execute = AsyncMock()
    redis_mock.pipeline = MagicMock(return_value=pipe_mock)
    svc = _make_service(redis_mock)
    batch = DirtyBatchIn(session_id="s1", org_id="o1", modified=["h1", "h2"])
    result = asyncio.run(svc.apply_dirty_batch("drawing-abc", batch))
    assert result.next_mode   == "FULL_RESYNC"
    assert result.reason      == "NO_SNAPSHOT"
    assert result.requires_upload == "snapshot"
    assert result.status      == "accepted"
    assert result.current_snapshot_id   is None
    assert result.current_snapshot_path is None
    # Redis pipeline에 4개 키가 올바르게 저장됐는지 확인
    set_calls = {c.args[0]: c.args[1] for c in pipe_mock.set.call_args_list}
    assert set_calls["drawing:drawing-abc:changeMode"]    == "FULL_RESYNC_PENDING"
    assert set_calls["drawing:drawing-abc:status"]        == "DIRTY"
    assert set_calls["drawing:drawing-abc:dirtyCount"]    == "2"
    assert "drawing:drawing-abc:lastUpdatedAt" in set_calls


def test_apply_dirty_batch_no_snapshot_path_returns_full_resync():
    """snapshot_id 있지만 path가 없어도 FULL_RESYNC 반환."""
    redis_mock = AsyncMock()
    redis_mock.exists = AsyncMock(return_value=0)
    redis_mock.sadd   = AsyncMock(return_value=1)
    redis_mock.expire = AsyncMock(return_value=1)
    redis_mock.scard  = AsyncMock(side_effect=[2, 0, 0, 0, 0])
    redis_mock.get    = AsyncMock(side_effect=["0", "0", "snap_abc", None])  # path=None
    redis_mock.delete = AsyncMock(return_value=1)
    redis_mock.set    = AsyncMock(return_value=True)
    pipe_mock = AsyncMock()
    pipe_mock.set     = MagicMock()
    pipe_mock.execute = AsyncMock()
    redis_mock.pipeline = MagicMock(return_value=pipe_mock)
    svc = _make_service(redis_mock)
    batch = DirtyBatchIn(session_id="s1", org_id="o1", modified=["h1", "h2"])
    result = asyncio.run(svc.apply_dirty_batch("drawing-abc", batch))
    assert result.next_mode == "FULL_RESYNC"
    assert result.reason    == "NO_SNAPSHOT"


def test_start_resync_acquires_lock():
    redis_mock = AsyncMock()
    redis_mock.set = AsyncMock(return_value=True)   # SET NX 성공
    pipe_mock = AsyncMock()
    pipe_mock.set     = MagicMock()   # pipeline.set은 동기 큐잉
    pipe_mock.execute = AsyncMock()
    redis_mock.pipeline = MagicMock(return_value=pipe_mock)
    svc = _make_service(redis_mock)
    result = asyncio.run(svc.start_resync("drawing-abc"))
    assert result.acquired is True
    assert result.resync_token is not None
    # pipeline에 status/changeMode/lastUpdatedAt 3개 set 호출됨
    assert pipe_mock.set.call_count == 3


def test_start_resync_fails_when_locked():
    redis_mock = AsyncMock()
    redis_mock.set = AsyncMock(return_value=None)  # SET NX 실패 (이미 lock)
    svc = _make_service(redis_mock)
    result = asyncio.run(svc.start_resync("drawing-abc"))
    assert result.acquired is False
    assert result.resync_token is None


def test_mark_resync_failed_sets_status():
    redis_mock = AsyncMock()
    redis_mock.get = AsyncMock(return_value="my-token")
    pipe_mock = AsyncMock()
    pipe_mock.set    = MagicMock()
    pipe_mock.delete = MagicMock()
    pipe_mock.execute = AsyncMock()
    redis_mock.pipeline = MagicMock(return_value=pipe_mock)
    svc = _make_service(redis_mock)
    asyncio.run(svc.mark_resync_failed("drawing-abc", "upload failed", "my-token"))
    # set이 4회(status, changeMode, lastError, lastUpdatedAt) 호출됨
    assert pipe_mock.set.call_count == 4
    set_calls = {c.args[0]: c.args[1] for c in pipe_mock.set.call_args_list}
    assert set_calls["drawing:drawing-abc:status"]     == "RESYNC_FAILED"
    assert set_calls["drawing:drawing-abc:changeMode"] == "FULL_RESYNC_PENDING"
    assert set_calls["drawing:drawing-abc:lastError"]  == "upload failed"
    pipe_mock.delete.assert_called_once()  # lock 해제됨


def test_assert_s3_object_exists_raises_when_missing():
    s3_mock = MagicMock()
    s3_mock.head_object_size = MagicMock(return_value=None)
    svc = _make_service(s3_mock=s3_mock)
    with pytest.raises(ValueError, match="S3 object not found"):
        asyncio.run(svc._assert_s3_object_exists("missing-key"))


def test_assert_s3_object_exists_raises_when_empty():
    s3_mock = MagicMock()
    s3_mock.head_object_size = MagicMock(return_value=0)
    svc = _make_service(s3_mock=s3_mock)
    with pytest.raises(ValueError, match="S3 object empty"):
        asyncio.run(svc._assert_s3_object_exists("empty-key"))


def test_presign_snapshot_upload_returns_result():
    s3_mock = MagicMock()
    s3_mock.generate_presigned_put_url = MagicMock(return_value="https://s3.example.com/upload")
    s3_mock.s3_uri_from_key = MagicMock(return_value="s3://bucket/orgs/o1/d1/snap_abc/entities.json")
    svc = _make_service(s3_mock=s3_mock)
    result = asyncio.run(svc.presign_snapshot_upload("d1", "o1"))
    assert result.resource_id.startswith("snap_")
    assert result.s3_uri.startswith("s3://")
    assert result.upload_url.startswith("https://")
    assert result.expires_in == 900


def test_commit_delta_rejects_base_snapshot_mismatch():
    redis_mock = AsyncMock()
    redis_mock.get = AsyncMock(return_value="snap_current")
    s3_mock = MagicMock()
    s3_mock.head_object_size = MagicMock(return_value=1024)
    s3_mock.s3_key_from_uri = MagicMock(return_value="orgs/o1/d1/deltas/delta_x.json")
    svc = _make_service(redis_mock, s3_mock)
    from backend.services.drawing_state_service import ChangedHandles, ConflictError
    with pytest.raises(ConflictError):
        asyncio.run(svc.commit_delta(
            drawing_id="d1", delta_id="delta_x",
            s3_key="orgs/o1/d1/deltas/delta_x.json",
            s3_uri="s3://bucket/orgs/o1/d1/deltas/delta_x.json",
            delta_size=1024, base_snapshot_id="snap_old",  # mismatch
            changed_handles=ChangedHandles(),
        ))


# ── Task 2 (Issue 7) 테스트 ─────────────────────────────────────────────────────

def test_commit_delta_dirty_threshold_triggers_full_resync_pending():
    """delta commit 후 dirty_count >= DIRTY_THRESHOLD면 changeMode=FULL_RESYNC_PENDING."""
    redis_mock = AsyncMock()
    # get 호출 순서: (1) currentSnapshotId, (2) pending_key (Task 3 추가 예정 → 여기선 None)
    redis_mock.get     = AsyncMock(side_effect=["snap_current", None])
    redis_mock.rpush   = AsyncMock(return_value=1)
    redis_mock.expire  = AsyncMock(return_value=1)
    redis_mock.incr    = AsyncMock(return_value=1)      # new_delta_count = 1
    redis_mock.incrby  = AsyncMock(return_value=1024)   # new_delta_size  = 1024
    redis_mock.set     = AsyncMock(return_value=True)
    redis_mock.delete  = AsyncMock(return_value=1)
    redis_mock.srem    = AsyncMock(return_value=1)
    # dirty_count > DIRTY_THRESHOLD (500)
    redis_mock.scard   = AsyncMock(side_effect=[DIRTY_THRESHOLD + 1, 0, 0, 0, 0])
    pipe_mock = AsyncMock()
    pipe_mock.set     = MagicMock()
    pipe_mock.execute = AsyncMock()
    redis_mock.pipeline = MagicMock(return_value=pipe_mock)

    s3_mock = MagicMock()
    s3_mock.head_object_size = MagicMock(return_value=1024)

    svc = _make_service(redis_mock, s3_mock)
    asyncio.run(svc.commit_delta(
        drawing_id="d1", delta_id="delta_x",
        s3_key="orgs/o1/drawings/d1/deltas/delta_x.json",
        s3_uri="s3://bucket/orgs/o1/drawings/d1/deltas/delta_x.json",
        delta_size=1024, base_snapshot_id="snap_current",
        changed_handles=ChangedHandles(),
    ))
    set_calls = {c.args[0]: c.args[1] for c in pipe_mock.set.call_args_list}
    assert set_calls.get("drawing:d1:changeMode") == "FULL_RESYNC_PENDING"


# ── Task 6 테스트 ──────────────────────────────────────────────────────────────

SNAPSHOT = {
    "entities": [
        {"handle": "A1", "type": "LINE", "layer": "0"},
        {"handle": "A2", "type": "CIRCLE", "layer": "FIRE"},
    ],
    "layers": [
        {"name": "0"}, {"name": "FIRE"},
    ],
}

DELTA_MODIFY = {
    "base_snapshot_id": "snap_abc",
    "modified":  [{"handle": "A1", "type": "LINE", "layer": "PIPE"}],
    "appended":  [{"handle": "A3", "type": "ARC",  "layer": "0"}],
    "erased":    [],
    "layer_added":   [],
    "layer_deleted": [],
}

DELTA_ERASE = {
    "base_snapshot_id": "snap_abc",
    "modified":  [],
    "appended":  [],
    "erased":    ["A2"],
    "layer_added":   [{"name": "NEW_LAYER"}],
    "layer_deleted": ["FIRE"],
}


def test_merge_snapshot_delta_modified():
    result = DrawingStateService.merge_snapshot_delta(SNAPSHOT, DELTA_MODIFY)
    entities = {e["handle"]: e for e in result["entities"]}
    assert entities["A1"]["layer"] == "PIPE"   # modified
    assert "A3" in entities                    # appended
    assert result["entity_count"] == 3


def test_merge_snapshot_delta_erased_and_layer():
    result = DrawingStateService.merge_snapshot_delta(SNAPSHOT, DELTA_ERASE)
    handles = {e["handle"] for e in result["entities"]}
    assert "A2" not in handles                 # erased
    layers = {l["name"] for l in result["layers"]}
    assert "FIRE" not in layers                # layer_deleted
    assert "NEW_LAYER" in layers               # layer_added


def test_merge_erased_wins_over_appended_in_same_delta():
    snap = {"entities": [], "layers": []}
    delta = {
        "base_snapshot_id": "snap_abc",
        "modified": [], "erased": ["H1"], "layer_added": [], "layer_deleted": [],
        "appended": [{"handle": "H1", "type": "LINE", "layer": "0"}],
    }
    result = DrawingStateService.merge_snapshot_delta(snap, delta)
    handles = {e["handle"] for e in result["entities"]}
    assert "H1" not in handles  # erased 우선


def test_merge_snapshot_deltas_sequential():
    result = DrawingStateService.merge_snapshot_deltas(SNAPSHOT, [DELTA_MODIFY, DELTA_ERASE])
    handles = {e["handle"] for e in result["entities"]}
    assert "A2" not in handles   # erased by DELTA_ERASE
    assert "A3" in handles       # appended by DELTA_MODIFY


def test_merge_missing_handle_skipped():
    snap = {"entities": [{"type": "LINE", "layer": "0"}], "layers": []}  # handle 없음
    delta = {
        "base_snapshot_id": "snap_abc",
        "modified": [{"handle": "X", "layer": "A"}],
        "appended": [], "erased": [], "layer_added": [], "layer_deleted": [],
    }
    result = DrawingStateService.merge_snapshot_delta(snap, delta)
    assert result["entity_count"] == 1  # handle 없는 entity는 무시, modified의 X는 upsert되어 1개


def test_load_merged_drawing_no_deltas():
    redis_mock = AsyncMock()
    redis_mock.get = AsyncMock(side_effect=[
        "snap_abc",          # status
        None,                # changeMode
        None,                # dirtyCount
        "0",                 # deltaCount
        "0",                 # deltaSize
        "snap_abc",          # currentSnapshotId
        "s3://bucket/snap.json",  # currentSnapshotPath
        None,                # latestDeltaPath
        None,                # pendingAfterResync
        None,                # lastUpdatedAt
        None,                # lastError
    ])
    redis_mock.lrange = AsyncMock(return_value=[])   # no delta paths
    s3_mock = AsyncMock()
    s3_mock.load_json = AsyncMock(return_value={"entities": [], "layers": []})
    svc = _make_service(redis_mock, s3_mock)
    result = asyncio.run(svc.load_merged_drawing("drawing-abc"))
    assert result == {"entities": [], "layers": []}


def test_load_merged_drawing_stale_deltas_delete_latest_delta_path():
    redis_mock = AsyncMock()
    redis_mock.get = AsyncMock(side_effect=[
        "REVIEW_REQUIRED",    # status
        "INCREMENTAL_READY",  # changeMode
        "0",                  # dirtyCount
        "1",                  # deltaCount
        "100",                # deltaSize
        "snap_abc",           # currentSnapshotId
        "s3://bucket/snap.json",  # currentSnapshotPath
        "s3://bucket/stale-delta.json",  # latestDeltaPath
        None,                 # pendingAfterResync
        None,                 # lastUpdatedAt
        None,                 # lastError
    ])
    redis_mock.lrange = AsyncMock(return_value=["s3://bucket/stale-delta.json"])
    pipe_mock = AsyncMock()
    pipe_mock.delete = MagicMock()
    pipe_mock.set = MagicMock()
    pipe_mock.execute = AsyncMock()
    redis_mock.pipeline = MagicMock(return_value=pipe_mock)

    s3_mock = AsyncMock()
    s3_mock.load_json = AsyncMock(side_effect=[
        SNAPSHOT,
        {**DELTA_MODIFY, "base_snapshot_id": "snap_old"},
    ])
    svc = _make_service(redis_mock, s3_mock)

    result = asyncio.run(svc.load_merged_drawing("drawing-abc"))

    assert result == SNAPSHOT
    delete_keys = [call.args[0] for call in pipe_mock.delete.call_args_list]
    assert "drawing:drawing-abc:deltaPaths" in delete_keys
    assert "drawing:drawing-abc:latestDeltaPath" in delete_keys
    set_calls = {call.args[0]: call.args[1] for call in pipe_mock.set.call_args_list}
    assert set_calls["drawing:drawing-abc:deltaCount"] == "0"
    assert set_calls["drawing:drawing-abc:deltaSize"] == "0"


def test_load_merged_drawing_stale_deltas_refresh_latest_delta_path():
    redis_mock = AsyncMock()
    redis_mock.get = AsyncMock(side_effect=[
        "REVIEW_REQUIRED",    # status
        "INCREMENTAL_READY",  # changeMode
        "0",                  # dirtyCount
        "3",                  # deltaCount
        "300",                # deltaSize
        "snap_abc",           # currentSnapshotId
        "s3://bucket/snap.json",  # currentSnapshotPath
        "s3://bucket/stale-delta.json",  # latestDeltaPath
        None,                 # pendingAfterResync
        None,                 # lastUpdatedAt
        None,                 # lastError
    ])
    redis_mock.lrange = AsyncMock(return_value=[
        "s3://bucket/stale-delta.json",
        "s3://bucket/valid-1.json",
        "s3://bucket/valid-2.json",
    ])
    pipe_mock = AsyncMock()
    pipe_mock.delete = MagicMock()
    pipe_mock.rpush = MagicMock()
    pipe_mock.set = MagicMock()
    pipe_mock.execute = AsyncMock()
    redis_mock.pipeline = MagicMock(return_value=pipe_mock)

    s3_mock = AsyncMock()
    s3_mock.load_json = AsyncMock(side_effect=[
        SNAPSHOT,
        {**DELTA_MODIFY, "base_snapshot_id": "snap_old"},
        DELTA_MODIFY,
        DELTA_ERASE,
    ])
    svc = _make_service(redis_mock, s3_mock)

    result = asyncio.run(svc.load_merged_drawing("drawing-abc"))

    handles = {entity["handle"] for entity in result["entities"]}
    assert "A2" not in handles
    assert "A3" in handles
    pipe_mock.rpush.assert_any_call("drawing:drawing-abc:deltaPaths", "s3://bucket/valid-1.json")
    pipe_mock.rpush.assert_any_call("drawing:drawing-abc:deltaPaths", "s3://bucket/valid-2.json")
    set_calls = {call.args[0]: call.args[1] for call in pipe_mock.set.call_args_list}
    assert set_calls["drawing:drawing-abc:latestDeltaPath"] == "s3://bucket/valid-2.json"
    assert set_calls["drawing:drawing-abc:deltaCount"] == "2"


# ── Task 3 (Issue 8) 테스트 ─────────────────────────────────────────────────────

def test_commit_snapshot_rejects_wrong_key():
    """pending key와 다른 s3_key로 commit 시도 → ValueError, pipeline 미실행."""
    redis_mock = AsyncMock()
    # get 호출: pending_key (존재) → 올바른 key 반환
    redis_mock.get    = AsyncMock(return_value="orgs/o1/drawings/d1/snapshots/snap_abc/entities.json")
    redis_mock.delete = AsyncMock(return_value=1)
    s3_mock = MagicMock()
    s3_mock.head_object_size = MagicMock(return_value=1024)
    svc = _make_service(redis_mock, s3_mock)
    with pytest.raises(ValueError, match="s3_key mismatch"):
        asyncio.run(svc.commit_snapshot(
            drawing_id="d1", snapshot_id="snap_abc",
            s3_key="orgs/WRONG/path/entities.json",
            s3_uri="s3://bucket/orgs/WRONG/path/entities.json",
            entity_count=1, revision_hash="abcd",
        ))
    redis_mock.pipeline.assert_not_called()


def test_commit_delta_rejects_wrong_key():
    """pending key와 다른 s3_key로 delta commit 시도 → ValueError, pipeline 미실행."""
    redis_mock = AsyncMock()
    redis_mock.get = AsyncMock(side_effect=[
        "snap_current",                                 # currentSnapshotId
        "orgs/o1/drawings/d1/deltas/delta_x.json",     # pending key (올바른 키)
    ])
    redis_mock.delete = AsyncMock(return_value=1)
    s3_mock = MagicMock()
    s3_mock.head_object_size = MagicMock(return_value=1024)
    svc = _make_service(redis_mock, s3_mock)
    with pytest.raises(ValueError, match="s3_key mismatch"):
        asyncio.run(svc.commit_delta(
            drawing_id="d1", delta_id="delta_x",
            s3_key="orgs/WRONG/path.json",
            s3_uri="s3://bucket/orgs/WRONG/path.json",
            delta_size=1024, base_snapshot_id="snap_current",
            changed_handles=ChangedHandles(),
        ))
    redis_mock.pipeline.assert_not_called()


def test_presign_snapshot_stores_pending_key():
    """presign_snapshot_upload가 Redis에 pending key를 저장한다."""
    redis_mock = AsyncMock()
    redis_mock.set = AsyncMock(return_value=True)
    s3_mock = MagicMock()
    s3_mock.generate_presigned_put_url = MagicMock(return_value="https://s3.example.com/up")
    s3_mock.s3_uri_from_key = MagicMock(return_value="s3://bucket/key")
    svc = _make_service(redis_mock, s3_mock)
    result = asyncio.run(svc.presign_snapshot_upload("d1", "o1"))
    set_keys = [c.args[0] for c in redis_mock.set.call_args_list]
    pending_keys = [k for k in set_keys if "pending_key" in k]
    assert len(pending_keys) == 1
    assert result.resource_id in pending_keys[0]


def test_presign_delta_stores_pending_key():
    """presign_delta_upload가 Redis에 pending key를 저장한다."""
    redis_mock = AsyncMock()
    redis_mock.set = AsyncMock(return_value=True)
    s3_mock = MagicMock()
    s3_mock.generate_presigned_put_url = MagicMock(return_value="https://s3.example.com/up")
    s3_mock.s3_uri_from_key = MagicMock(return_value="s3://bucket/key")
    svc = _make_service(redis_mock, s3_mock)
    result = asyncio.run(svc.presign_delta_upload("d1", "o1"))
    set_keys = [c.args[0] for c in redis_mock.set.call_args_list]
    pending_keys = [k for k in set_keys if "pending_key" in k]
    assert len(pending_keys) == 1
    assert result.resource_id in pending_keys[0]
