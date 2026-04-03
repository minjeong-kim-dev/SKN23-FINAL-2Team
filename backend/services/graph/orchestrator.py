"""
File    : backend/services/graph/orchestrator.py
Author  : 양창일
WBS     : AI-01
Create  : 2026-04-03
Description :
    LangGraph 기반 멀티에이전트 오케스트레이션 그래프.
    복수 에이전트 선택 시 도메인 노드를 병렬로 실행하고
    결과를 통일된 JSON 포맷으로 합산 반환한다.

    그래프 구조:
        START
          ↓
        entity_parser          ← 도면 JSON → 구조화 엔티티 (공통)
          ↓
        [agent_router]         ← 선택된 에이전트 종류에 따라 분기
          ↓ (병렬)
        elec_node | pipe_node | arch_node | fire_node | free_node
          ↓
        annotation_gen         ← 위반 목록 → RevCloud 주석 데이터 생성
          ↓
        END

TODO(양창일):
    - LangGraph StateGraph 노드 연결 구현
    - 병렬 실행 (Send API) 구현
    - AI-03 재질문 로직: 도메인 불확실 시 HumanNode로 분기
"""

from backend.services.graph.state import GraphState

# TODO(양창일): langgraph 설치 후 아래 주석 해제
# from langgraph.graph import StateGraph, START, END
# from backend.services.graph.nodes.entity_parser import entity_parser_node
# from backend.services.graph.nodes.annotation_gen import annotation_gen_node


async def run_graph(state: GraphState) -> GraphState:
    """
    그래프를 실행하고 최종 상태를 반환한다.
    agent_service.py에서 호출한다.

    TODO(양창일): StateGraph 구성 후 graph.ainvoke(state) 로 교체
    """
    # stub — 현재는 순차 실행으로 대체
    from backend.services.graph.nodes.entity_parser import entity_parser_node
    from backend.services.graph.nodes.annotation_gen import annotation_gen_node

    state = await entity_parser_node(state)
    # TODO: 에이전트 노드 병렬 실행
    state = await annotation_gen_node(state)
    return state
