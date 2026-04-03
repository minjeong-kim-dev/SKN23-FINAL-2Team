"""
File    : tests/test_agents/test_entity_parser.py
Author  : 양창일
WBS     : TEST-01, EVAL-02, QA-03~04
Create  : 2026-04-03
Description :
    EntityParser 노드 단위 테스트.
    CAD JSON 입력 → 구조화 엔티티 변환 정확도 검증.

    평가 지표 (EVAL-02):
        - 엔티티 타입별 추출 정밀도/재현율/F1
        - Ground Truth: 수작업으로 라벨링한 도면 데이터

TODO(양창일):
    - Ground Truth 도면 데이터 10장 확보 (QA-03)
    - 의도적 오류 3~5개 삽입 도면으로 검출력 테스트 (QA-04)
"""

import pytest
from backend.services.graph.nodes.entity_parser import entity_parser_node


@pytest.mark.asyncio
async def test_entity_parser_extracts_layers(sample_cad_json):
    state = {
        "session_id": "test",
        "agent_types": ["전기"],
        "message": "",
        "cad_json": sample_cad_json,
        "entities": {},
        "agent_results": [],
        "annotations": [],
        "final_reply": "",
        "violations": [],
        "sources": [],
    }
    result = await entity_parser_node(state)
    assert result["entities"]["layers"] == ["0", "전기", "배관"]


@pytest.mark.asyncio
async def test_entity_parser_counts_lines(sample_cad_json):
    state = {
        "session_id": "test", "agent_types": ["전기"], "message": "",
        "cad_json": sample_cad_json, "entities": {}, "agent_results": [],
        "annotations": [], "final_reply": "", "violations": [], "sources": [],
    }
    result = await entity_parser_node(state)
    assert len(result["entities"]["lines"]) == 1
