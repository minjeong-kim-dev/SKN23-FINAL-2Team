"""
File    : backend/services/graph/review_graph.py
Author  : 양창일
Create  : 2026-04-14
Description : review_agent_node 와 memory_summary_node 를 실제 LangGraph 워크플로우에 연결하는 공통 그래프 빌더

Modification History :
    - 2026-04-14 (양창일) : review_agent_node 연결용 공통 LangGraph 추가
    - 2026-04-15 (양창일) : 메모리 요약 노드를 후속 단계로 연결
    - 2026-04-17 (송주엽) : build_review_graph 파라미터화 — 배관 그래프 통합
                            piping_review_graph를 이 파일에서 함께 생성
"""

from typing import Callable

from langgraph.graph import END, START, StateGraph

from backend.services.graph.nodes.memory_summary_node import memory_summary_node
from backend.services.graph.nodes.piping_review_node import piping_review_node
from backend.services.graph.nodes.review_agent_template import review_agent_node
from backend.services.graph.state import AgentState


def build_review_graph(node_fn: Callable = review_agent_node):
    workflow = StateGraph(AgentState)
    workflow.add_node("domain_node", node_fn)
    workflow.add_node("memory_summary_node", memory_summary_node)
    workflow.add_edge(START, "domain_node")
    workflow.add_edge("domain_node", "memory_summary_node")
    workflow.add_edge("memory_summary_node", END)
    return workflow.compile()


review_graph = build_review_graph()
piping_review_graph = build_review_graph(node_fn=piping_review_node)
