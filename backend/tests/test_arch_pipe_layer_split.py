"""arch_pipe_layer_split: 레이어 분리·기하 힌트 단위 테스트."""

from __future__ import annotations

from backend.services.arch_pipe_layer_split import (
    build_piping_review_layout,
    classify_layer_role,
    compute_arch_mep_spatial_hints,
    split_entities_by_layer_role,
)


def test_classify_mep_prefix_ncs() -> None:
    assert classify_layer_role("M-PIPE-01", ncs_mep_prefix=True) == "mep"
    assert classify_layer_role("A-WALL", ncs_mep_prefix=True) == "arch"
    assert classify_layer_role("G-LOUNGE", ncs_mep_prefix=True) == "unknown"


def test_split_exclude_unknown() -> None:
    ents = [
        {"handle": "1", "layer": "A-WALL", "bbox": {"x1": 0, "y1": 0, "x2": 1, "y2": 1}},
        {"handle": "2", "layer": "WEIRD", "bbox": {"x1": 0, "y1": 0, "x2": 1, "y2": 1}},
        {"handle": "3", "layer": "L4", "bbox": {"x1": 0, "y1": 0, "x2": 1, "y2": 1}},
    ]
    arch, rev, aux, unk = split_entities_by_layer_role(
        ents, include_unknown_in_review=False, ncs_mep_prefix=True
    )
    assert len(arch) == 1
    assert len(unk) == 1
    assert all(
        (e.get("layer") in ("A-WALL",) or e.get("layer") == "L4") for e in rev
    )
    assert not any(e.get("layer") == "WEIRD" for e in rev)


def test_spatial_hints() -> None:
    arch = [{"handle": "a1", "layer": "A-WALL", "bbox": {"x1": 0, "y1": 0, "x2": 2, "y2": 2}}]
    mep = [{"handle": "m1", "layer": "L4", "bbox": {"x1": 5, "y1": 0, "x2": 6, "y2": 1}}]
    h = compute_arch_mep_spatial_hints(arch, mep, max_pairs=4)
    assert h["pairs"] and h["pairs"][0]["edge_separation_drawing"] >= 0


def test_build_layout_has_keys() -> None:
    data = {
        "entities": [
            {
                "handle": "1",
                "type": "LINE",
                "layer": "A-WALL",
                "bbox": {"x1": 0, "y1": 0, "x2": 2, "y2": 2},
            },
            {
                "handle": "2",
                "type": "LINE",
                "layer": "L4",
                "bbox": {"x1": 5, "y1": 0, "x2": 6, "y2": 1},
            },
        ],
        "layers": [
            {"name": "A-WALL", "entity_count": 1, "is_on": True},
            {"name": "L4", "entity_count": 1, "is_on": True},
        ],
    }
    out = build_piping_review_layout(
        data, include_unknown_in_review=True, ncs_mep_prefix=True, org_id=None
    )
    assert out["schema"] == "piping_split_v1"
    assert "layer_roles" in out
    assert "layers_indexed" in out
    assert "spatial_hints" in out
    mep0 = (out["mep_review"]["entities"] or [None])[0] or {}
    assert "layer_role" in mep0
