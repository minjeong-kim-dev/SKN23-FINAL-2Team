"""
File    : backend/test/test_electric_agent.py
Author  : 김지우
Create  : 2026-04-17
Description : 전기 도메인 단위테스트

Modification History :
    - 2026-04-17 (김지우) : 단위테스트
"""

import pytest
import json
from unittest.mock import AsyncMock, patch, MagicMock

# 실제 프로젝트 경로에 맞게 임포트
from backend.services.agents.electric.sub.mapping import MappingAgent
from backend.services.agents.electric.sub.drawing import DrawingAgent
from backend.services.graph.electric_review_graph import route_after_finalize
from backend.services.graph.nodes.electric_review_node import modification_node

# 테스트 1: 순수 파이썬 로직 (Mapping 부하 연산)
def test_mapping_load_analysis():
    """전력망 토폴로지를 기반으로 하위 부하가 상위로 정확히 합산되는지 테스트"""
    agent = MappingAgent()
    
    # 가상의 추출된 장비 데이터 (1개 패널, 2개 콘센트)
    equipments = [
        {"id": "PANEL-1", "capacity": 3000, "load": 0},
        {"id": "OUTLET-A", "capacity": 0, "load": 500},
        {"id": "OUTLET-B", "capacity": 0, "load": 2600}
    ]
    # 가상의 트리 구조
    topology = {
        "PANEL-1": {"connected_children": ["OUTLET-A", "OUTLET-B"]},
        "OUTLET-A": {"connected_children": []},
        "OUTLET-B": {"connected_children": []}
    }
    
    result = agent._analyze_loads(equipments, topology)
    
    # 패널의 총 부하 = 500 + 2600 = 3100
    assert result["PANEL-1"]["total_load"] == 3100
    # 패널 용량(3000) 초과 확인
    assert result["PANEL-1"]["total_load"] > result["PANEL-1"]["capacity"]

# 테스트 2: 스키마 및 데이터 변환 (DrawingAgent)
def test_drawing_command_generation():
    """PendingFix 규격이 C# 전용 JSON 명령어로 정확히 번역되는지 테스트"""
    agent = DrawingAgent()
    
    pending_fixes = [
        {
            "fix_id": "FIX-01",
            "handle": "A1B2",
            "action": "MOVE",
            "proposed_fix": {"x": 1000, "y": 2000, "z": 0}
        },
        {
            "fix_id": "FIX-02",
            "handle": "C3D4",
            "action": "REMOVE_OR_TURN_OFF"
        }
    ]
    
    result_json = agent.generate_command(pending_fixes)
    result_dict = json.loads(result_json)
    
    assert len(result_dict["actions"]) == 2
    assert result_dict["actions"][0]["command_type"] == "MOVE_EQUIPMENT"
    assert result_dict["actions"][0]["parameters"]["target_position"]["x"] == 1000
    assert result_dict["actions"][1]["command_type"] == "REMOVE_EQUIPMENT"

# 테스트 3: LangGraph 라우팅 조건 검증
def test_route_after_finalize():
    """위반 사항 유무에 따라 그래프가 올바른 다음 노드를 가리키는지 테스트"""
    # 1. 위반 사항이 있는 상태
    state_with_violation = {
        "review_result": {
            "is_violation": True,
            "violations": [{"object_id": "TR-01", "violation_type": "DISTANCE_ERROR"}]
        }
    }
    assert route_after_finalize(state_with_violation) == "modify"

    # 2. 위반 사항이 없는 정상 상태
    state_clean = {
        "review_result": {
            "is_violation": False,
            "violations": []
        }
    }
    assert route_after_finalize(state_clean) == "end"
    
    # 3. 재시도 상태
    state_retry = {"current_step": "finalize_retry"}
    assert route_after_finalize(state_retry) == "retry_finalize"

# 테스트 4: 비동기 노드 실행 및 LLM 의존성 모킹(Mocking)
@pytest.mark.asyncio
@patch("backend.services.graph.nodes.electric_review_node.mod_agent")
async def test_modification_node(mock_mod_agent):
    """
    ModificationNode가 위반 사항을 받아 PendingFix 규격으로 
    포장하는지 테스트 (LLM 연산은 Mocking으로 대체)
    """
    # LLM이 연산할 결과값을 가짜(Mock)로 주입
    mock_mod_agent._calculate_new_position.return_value = {
        "action": "MOVE",
        "new_coordinates": {"x": 1500, "y": 300, "z": 0}
    }
    
    # 초기 State 세팅
    test_state = {
        "review_result": {
            "violations": [{"object_id": "EQ-99", "violation_type": "DISTANCE", "suggestion": "오른쪽으로 이동"}]
        },
        "drawing_data": {"equipments": {"EQ-99": {"x": 1000, "y": 300}}}
    }
    
    # 노드 실행
    result_state = await modification_node(test_state)
    
    # 결과 검증
    pending_fixes = result_state["pending_fixes"]
    assert len(pending_fixes) == 1
    assert pending_fixes[0]["equipment_id"] == "EQ-99"
    assert pending_fixes[0]["action"] == "MOVE"
    assert pending_fixes[0]["proposed_fix"]["x"] == 1500