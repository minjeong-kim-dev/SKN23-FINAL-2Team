from backend.services.agents.pipe.sub.drawing_qa_checker import run_drawing_qa_checks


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
