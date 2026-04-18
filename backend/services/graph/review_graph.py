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
from typing import Callable

from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from backend.services.graph.state import AgentState

# 공통 및 일반 도메인 노드 임포트
from backend.services.graph.nodes.memory_summary_node import memory_summary_node
from backend.services.graph.nodes.review_agent_template import review_agent_node
from backend.services.graph.nodes.piping_review_node import piping_review_node

# 전기(elec) 전용 노드 및 툴 임포트
from backend.services.graph.nodes.electric_review_node import (
    mapping_node as elec_mapping,
    agent_node as elec_agent,
    finalize_node as elec_finalize,
    modification_node as elec_mod
)
from backend.services.agents.common.tools.electric_tools import ELECTRIC_TOOLS

# 1. 전기 도메인용 라우팅 함수
def route_post_review(state: AgentState):
    if state.get("current_step") == "finalize_retry":
        return "retry"
    
    review_result = state.get("review_result", {})
    if review_result.get("is_violation") or state.get("pending_fixes"):
        return "modify"
    return "end"

# 2. 선형 워크플로우 빌더 (건축, 소방, 배관용)
def build_review_graph(node_fn: Callable = review_agent_node):
    workflow = StateGraph(AgentState)
    workflow.add_node("domain_node", node_fn)
    workflow.add_node("memory_summary_node", memory_summary_node)
    
    workflow.add_edge(START, "domain_node")
    workflow.add_edge("domain_node", "memory_summary_node")
    workflow.add_edge("memory_summary_node", END)
    return workflow.compile()

# 3. 도구 호출 루프 포함 워크플로우 빌더 (전기용)
def build_electric_graph():
    workflow = StateGraph(AgentState)
    
    workflow.add_node("mapping", elec_mapping)
    workflow.add_node("agent", elec_agent)
    workflow.add_node("tools", ToolNode(ELECTRIC_TOOLS))
    workflow.add_node("finalize", elec_finalize)
    workflow.add_node("modification", elec_mod)
    
    workflow.add_edge(START, "mapping")
    workflow.add_edge("mapping", "agent")
    
    workflow.add_conditional_edges(
        "agent",
        tools_condition,
        {"tools": "tools", "__end__": "finalize"}
    )
    workflow.add_edge("tools", "agent")
    
    workflow.add_conditional_edges(
        "finalize",
        route_post_review,
        {"retry": "finalize", "modify": "modification", "end": END}
    )
    workflow.add_edge("modification", END)
    return workflow.compile()


piping_review_graph = build_review_graph(node_fn=piping_review_node)
electric_graph      = build_electric_graph() 
arch_review_graph = build_review_graph(node_fn=review_agent_node)
fire_review_graph = build_review_graph(node_fn=review_agent_node)
review_graph = build_review_graph()