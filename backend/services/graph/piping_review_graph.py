"""
File    : backend/services/graph/piping_review_graph.py
Author  : 송주엽
Create  : 2026-04-15
Description : piping_review_node 와 memory_summary_node 를 연결하는 배관 도메인 LangGraph 그래프

Modification History :
    - 2026-04-15 (송주엽) : 초기 생성 — review_graph 패턴과 동일하게 piping 노드 연결
"""

from langgraph.graph import END, START, StateGraph

from backend.services.graph.nodes.memory_summary_node import memory_summary_node
from backend.services.graph.nodes.piping_review_node import piping_review_node
from backend.services.graph.state import AgentState


def build_piping_review_graph():
    workflow = StateGraph(AgentState)
    workflow.add_node("piping_review_node", piping_review_node)
    workflow.add_node("memory_summary_node", memory_summary_node)
    workflow.add_edge(START, "piping_review_node")
    workflow.add_edge("piping_review_node", "memory_summary_node")
    workflow.add_edge("memory_summary_node", END)
    return workflow.compile()


piping_review_graph = build_piping_review_graph()
