from backend.services.agents.pipe.sub.drawing_qa_checker import run_drawing_qa_checks
from backend.services.agents.pipe.sub.topology import PipeTopologyBuilder


def test_qa_accepts_g_annotation_bridge_gap():
    elements = [
        {
            "handle": "A",
            "raw_type": "LINE",
            "layer_role": "mep",
            "start": {"x": 0, "y": 0},
            "end": {"x": 100, "y": 0},
        },
        {
            "handle": "B",
            "raw_type": "LINE",
            "layer_role": "mep",
            "start": {"x": 900, "y": 0},
            "end": {"x": 1000, "y": 0},
        },
    ]
    topology = {
        "pipe_runs": [
            {
                "handles": ["A", "B"],
                "total_length_mm": 1000,
                "connected_blocks": [],
                "material": "GAS",
            }
        ],
        "virtual_connections": [
            {
                "from_handle": "A",
                "to_handle": "B",
                "annotation_handles": ["T1"],
                "labels": ["G"],
                "gap_mm": 800,
            }
        ],
        "broken_gaps": [],
        "connection_mismatches": [],
    }

    issues = run_drawing_qa_checks(elements, topology, unit_factor=1.0)

    assert issues == []


def test_qa_suppresses_broken_gap_when_virtual_connection_exists():
    elements = [
        {
            "handle": "A",
            "raw_type": "LINE",
            "layer_role": "mep",
            "start": {"x": 0, "y": 0},
            "end": {"x": 100, "y": 0},
        },
        {
            "handle": "B",
            "raw_type": "LINE",
            "layer_role": "mep",
            "start": {"x": 900, "y": 0},
            "end": {"x": 1000, "y": 0},
        },
    ]
    topology = {
        "pipe_runs": [{"handles": ["A", "B"], "total_length_mm": 1000, "connected_blocks": []}],
        "virtual_connections": [
            {"from_handle": "A", "to_handle": "B", "annotation_handles": ["T1"], "labels": ["G"], "gap_mm": 800}
        ],
        # Defensive case: even if a stale/parallel detector reports the same
        # pair as a broken gap, QA must trust the annotation bridge.
        "broken_gaps": [{"from_handle": "A", "to_handle": "B", "gap_mm": 800}],
        "connection_mismatches": [],
    }

    issues = run_drawing_qa_checks(elements, topology, unit_factor=1.0)

    assert issues == []


def test_qa_flags_explicit_dangling_pipe_run():
    elements = [
        {
            "handle": "A",
            "raw_type": "LINE",
            "layer_role": "mep",
            "material": "GAS",
            "start": {"x": 0, "y": 0},
            "end": {"x": 1000, "y": 0},
        }
    ]
    topology = {
        "pipe_runs": [
            {
                "handles": ["A"],
                "total_length_mm": 1000,
                "connected_blocks": [],
                "material": "GAS",
            }
        ],
        "virtual_connections": [],
        "broken_gaps": [],
        "connection_mismatches": [],
    }

    issues = run_drawing_qa_checks(elements, topology, unit_factor=1.0)

    assert [i["issue_type"] for i in issues] == ["drawing_quality_dangling_pipe"]
    assert issues[0]["confidence_score"] >= 0.7


def test_qa_flags_broken_gap_with_local_segment_cloud():
    elements = [
        {
            "handle": "A",
            "raw_type": "LINE",
            "layer_role": "mep",
            "material": "GAS",
            "start": {"x": 0, "y": 0},
            "end": {"x": 100, "y": 0},
        },
        {
            "handle": "B",
            "raw_type": "LINE",
            "layer_role": "mep",
            "material": "GAS",
            "start": {"x": 140, "y": 0},
            "end": {"x": 1000, "y": 0},
        },
    ]
    topology = {
        "pipe_runs": [
            {
                "handles": ["A", "B"],
                "total_length_mm": 1000,
                "connected_blocks": [],
                "material": "GAS",
            }
        ],
        "virtual_connections": [],
        "broken_gaps": [
            {
                "from_handle": "A",
                "to_handle": "B",
                "gap_mm": 40,
                "from_point": {"x": 100, "y": 0},
                "to_point": {"x": 140, "y": 0},
            }
        ],
        "connection_mismatches": [],
    }

    issues = run_drawing_qa_checks(elements, topology, unit_factor=1.0)

    assert [i["issue_type"] for i in issues] == ["drawing_quality_pipe_gap"]
    action = issues[0]["proposed_action"]
    assert action["cloud_shape"] == "SEGMENT"
    assert action["cloud_from"] == {"x": 100, "y": 0}
    assert action["cloud_to"] == {"x": 140, "y": 0}


def test_topology_flags_connection_overshoot():
    elements = [
        {
            "handle": "H",
            "raw_type": "LINE",
            "layer_role": "mep",
            "material": "GAS",
            "start": {"x": 0, "y": 0},
            "end": {"x": 100, "y": 0},
        },
        {
            "handle": "V",
            "raw_type": "LINE",
            "layer_role": "mep",
            "material": "GAS",
            "start": {"x": 100, "y": -1000},
            "end": {"x": 100, "y": 100},
        },
    ]

    topology = PipeTopologyBuilder().build(elements, unit_factor=1.0)

    overshoots = topology["connection_overshoots"]
    assert len(overshoots) == 1
    assert overshoots[0]["connection_handle"] == "H"
    assert overshoots[0]["overshoot_handle"] == "V"
    assert overshoots[0]["overshoot_mm"] == 100


def test_qa_flags_connection_overshoot():
    elements = [
        {
            "handle": "H",
            "raw_type": "LINE",
            "layer_role": "mep",
            "material": "GAS",
            "start": {"x": 0, "y": 0},
            "end": {"x": 100, "y": 0},
        },
        {
            "handle": "V",
            "raw_type": "LINE",
            "layer_role": "mep",
            "material": "GAS",
            "start": {"x": 100, "y": -1000},
            "end": {"x": 100, "y": 100},
        },
    ]
    topology = {
        "pipe_runs": [
            {
                "handles": ["H", "V"],
                "total_length_mm": 1200,
                "connected_blocks": [],
                "material": "GAS",
            }
        ],
        "virtual_connections": [],
        "broken_gaps": [],
        "connection_mismatches": [],
        "connection_overshoots": [
            {
                "connection_handle": "H",
                "overshoot_handle": "V",
                "overshoot_mm": 100,
                "touch_point": {"x": 100, "y": 0},
                "overshoot_end": {"x": 100, "y": 100},
            }
        ],
    }

    issues = run_drawing_qa_checks(elements, topology, unit_factor=1.0)

    assert [i["issue_type"] for i in issues] == ["drawing_quality_connection_overshoot"]
    assert issues[0]["equipment_id"] == "V"
    assert issues[0]["proposed_action"]["type"] == "GEOMETRY"
    assert issues[0]["proposed_action"]["new_end"] == {"x": 100.0, "y": 0.0}
    assert issues[0]["proposed_action"]["cloud_shape"] == "L"
