# backend/tests/test_s3_manager_extensions.py
"""S3Manager 신규 메서드 단위 테스트 (S3 mocking 사용)"""
from unittest.mock import MagicMock, AsyncMock, patch
import pytest
from backend.utils.s3_manager import S3Manager


def _make_manager() -> S3Manager:
    mgr = S3Manager.__new__(S3Manager)
    mgr.bucket_name = "test-bucket"
    mgr.kms_key_id = None
    mgr.s3_client = MagicMock()
    return mgr


def test_generate_presigned_put_url_returns_url():
    mgr = _make_manager()
    mgr.s3_client.generate_presigned_url.return_value = "https://s3.example.com/upload"
    url = mgr.generate_presigned_put_url("orgs/o1/drawings/d1/snapshots/s1/entities.json", 900)
    assert url.startswith("https://")
    mgr.s3_client.generate_presigned_url.assert_called_once_with(
        "put_object",
        Params={"Bucket": "test-bucket", "Key": "orgs/o1/drawings/d1/snapshots/s1/entities.json",
                "ContentType": "application/json"},
        ExpiresIn=900,
    )


def test_head_object_returns_size():
    mgr = _make_manager()
    mgr.s3_client.head_object.return_value = {"ContentLength": 4096}
    size = mgr.head_object_size("orgs/o1/drawings/d1/snapshots/s1/entities.json")
    assert size == 4096


def test_head_object_missing_returns_none():
    from botocore.exceptions import ClientError
    mgr = _make_manager()
    mgr.s3_client.head_object.side_effect = ClientError(
        {"Error": {"Code": "404", "Message": "Not Found"}}, "HeadObject"
    )
    size = mgr.head_object_size("missing-key")
    assert size is None


def test_s3_uri_from_key():
    mgr = _make_manager()
    uri = mgr.s3_uri_from_key("orgs/o1/d/s/entities.json")
    assert uri == "s3://test-bucket/orgs/o1/d/s/entities.json"


def test_s3_key_from_uri_roundtrip():
    mgr = _make_manager()
    key = "orgs/o1/d/s/entities.json"
    uri = mgr.s3_uri_from_key(key)
    assert mgr.s3_key_from_uri(uri) == key


def test_s3_key_from_uri_wrong_bucket_raises():
    mgr = _make_manager()
    with pytest.raises(ValueError, match="버킷"):
        mgr.s3_key_from_uri("s3://other-bucket/some/key")


def test_load_json_calls_download():
    import asyncio
    mgr = _make_manager()
    mgr.download_json_async = AsyncMock(return_value={"entities": []})
    result = asyncio.run(mgr.load_json("s3://test-bucket/orgs/o1/snap.json"))
    assert result == {"entities": []}
    mgr.download_json_async.assert_called_once_with("orgs/o1/snap.json")
