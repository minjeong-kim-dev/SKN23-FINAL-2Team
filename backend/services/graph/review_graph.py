"""
File    : backend/services/graph/review_graph.py
Author  : 양창일
Create  : 2026-04-14
Description : review_agent_node 와 memory_summary_node 를 실제 LangGraph 워크플로우에 연결하는 공통 그래프 빌더

Modification History :
    - 2026-04-14 (양창일) : review_agent_node 연결용 공통 LangGraph 추가
    - 2026-04-15 (양창일) : 메모리 요약 노드를 후속 단계로 연결

    - 2026-04-17 (김지우) : 4개 도메인(electric, piping, architecture, fire)의 LangGraph 워크플로우를 조립하는 메인 그래프 빌더

    - 2026-04-17 (송주엽) : build_review_graph 파라미터화 — 배관 그래프 통합
                            piping_review_graph를 이 파일에서 함께 생성

    - 2026-04-18 (김지우) : 전기 도메인 그래프 인스턴스 추가 (electric_review_graph 파일 필요 부분만 가져옴)

"""
from __future__ import annotations

from typing import Any, Callable, Optional

from langgraph.graph import END, START, StateGraph

from backend.services.graph.state import AgentState

# 공통 및 일반 도메인 노드 임포트
from backend.services.graph.nodes.memory_summary_node import memory_summary_node
from backend.services.graph.nodes.review_agent_template import review_agent_node
from backend.services.graph.nodes.piping_review_node import piping_review_node

# 1. 선형 워크플로우 빌더 (건축, 소방, 배관용)
#    배관: LangGraph 노드 2개 — domain_node(=piping_review_node) → memory_summary_node.
#    내부에서 워크플로 핸들러가 query/review/action 서브에이전트 3갈래를 탄다(그래프 노드 수와 별개).
def build_review_graph(node_fn: Callable = review_agent_node):
    workflow = StateGraph(AgentState)
    workflow.add_node("domain_node", node_fn)
    workflow.add_node("memory_summary_node", memory_summary_node)
    
    workflow.add_edge(START, "domain_node")
    workflow.add_edge("domain_node", "memory_summary_node")
    workflow.add_edge("memory_summary_node", END)
    return workflow.compile()

# 2. 전기(elec) 도메인: 배관/일반 기동과 분리 — domain=="elec"일 때만 로드
_electric_graph_cache: Optional[Any] = None


def get_electric_graph():
    """
    전기 LangGraph. import 시점이 아니라 elec 도메인 요청 시 1회 빌드.
    (배관 파이프라인은 이 모듈 체인을 타지 않음)
    """
    global _electric_graph_cache
    if _electric_graph_cache is not None:
        return _electric_graph_cache

    from backend.services.agents.electric.schemas import ElectricAgentState
    from backend.services.graph.nodes.electric_review_node import (
        approval_node as elec_approval,
        evaluation_node as elec_evaluation,
        interpretation_node as elec_interpretation,
        mapping_node as elec_mapping,
        planning_node as elec_planning,
        query_node as elec_query,
        retrieval_node as elec_retrieval,
    )

    def route_electric_start(state: ElectricAgentState) -> str:
        if getattr(state, "user_query", None) and not getattr(
            state, "raw_drawing_data_path", None
        ):
            return "query"
        return "mapping"

    workflow = StateGraph(ElectricAgentState)
    workflow.add_node("mapping", elec_mapping)
    workflow.add_node("retrieval", elec_retrieval)
    workflow.add_node("interpretation", elec_interpretation)
    workflow.add_node("evaluation", elec_evaluation)
    workflow.add_node("planning", elec_planning)
    workflow.add_node("approval", elec_approval)
    workflow.add_node("query", elec_query)

    workflow.add_conditional_edges(START, route_electric_start)
    workflow.add_edge("mapping", "retrieval")
    workflow.add_edge("retrieval", "interpretation")
    workflow.add_edge("interpretation", "evaluation")
    workflow.add_edge("evaluation", "planning")
    workflow.add_edge("planning", "approval")
    workflow.add_edge("approval", END)
    workflow.add_edge("query", END)

    _electric_graph_cache = workflow.compile()
    return _electric_graph_cache


def build_electric_graph():
    """하위 호환: 전기 그래프 인스턴스(지연 생성)."""
    return get_electric_graph()


piping_review_graph = build_review_graph(node_fn=piping_review_node)
arch_review_graph = build_review_graph(node_fn=review_agent_node)
fire_review_graph = build_review_graph(node_fn=review_agent_node)
review_graph = build_review_graph()