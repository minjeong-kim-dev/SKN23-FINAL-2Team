"""
File    : backend/services/graph/review_graph.py
Author  : 양창일
Create  : 2026-04-14
Description : review_agent_node 와 memory_summary_node 를 실제 LangGraph 워크플로우에 연결하는 공통 그래프 빌더

Modification History :
    - 2026-04-14 (양창일) : review_agent_node 연결용 공통 LangGraph 추가
    - 2026-04-15 (양창일) : 메모리 요약 노드를 후속 단계로 연결
"""

from langgraph.graph import END, START, StateGraph

from backend.services.graph.nodes.memory_summary_node import memory_summary_node
from backend.services.graph.nodes.review_agent_template import review_agent_node
from backend.services.graph.state import AgentState


def build_review_graph():
    workflow = StateGraph(AgentState)
    workflow.add_node("review_node", review_agent_node)
    workflow.add_node("memory_summary_node", memory_summary_node)
    workflow.add_edge(START, "review_node")
    workflow.add_edge("review_node", "memory_summary_node")
    workflow.add_edge("memory_summary_node", END)
    return workflow.compile()


review_graph = build_review_graph()
