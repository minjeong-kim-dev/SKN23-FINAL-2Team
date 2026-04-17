"""
File    : services/graph/electric_review_graph.py
Author  : 김지우
Create  : 2026-04-17
Description : 전기 도메인 LangGraph (표준 Tool Calling 템플릿 적용)
"""

import json
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from pydantic import ValidationError

from backend.core.config import settings
from backend.services.graph.state import AgentState, ReviewResult
from backend.services.agents.common.tools.electric_tools import ELECTRIC_TOOLS
from backend.services.graph.nodes.electric_review_node import mapping_node, modification_node

# LLM 초기화 및 도구 바인딩
tool_enabled_llm = (
    ChatOpenAI(
        model="qwen3.5-27b-qlora",
        temperature=0,
        base_url=settings.VLLM_SERVER_URL,
        api_key=settings.VLLM_API_KEY,
    )
    .bind_tools(ELECTRIC_TOOLS)
    .with_retry(stop_after_attempt=3)
)

structured_llm = (
    ChatOpenAI(
        model="qwen3.5-27b-qlora",
        temperature=0,
        base_url=settings.VLLM_SERVER_URL,
        api_key=settings.VLLM_API_KEY,
    )
    .with_structured_output(ReviewResult)
    .with_retry(stop_after_attempt=3)
)

SYSTEM_PROMPT = """
너는 전기 도면 법규 검토 전문가다.
도면의 전력망 토폴로지와 부하 데이터를 기반으로 KEC 규정을 검토한다.
필요 시 도구를 호출하여 전압강하, 이격거리, 허용전류를 계산하라.
"""

def build_context_prompt(state: AgentState) -> str:
    drawing_data = json.dumps(state.get("drawing_data", {}), ensure_ascii=False)
    return f"[사용자 요청]\n{state.get('user_request', '')}\n\n[도면 데이터]\n{drawing_data}"

async def agent_node(state: AgentState) -> AgentState:
    context_prompt = build_context_prompt(state)
    response = await tool_enabled_llm.ainvoke(
        [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=f"{context_prompt}\n\n필요한 툴을 호출하거나 검토를 마무리하라."),
            *state.get("messages", []),
        ]
    )
    return {"messages": [response], "current_step": "cross_checked"}

async def finalize_node(state: AgentState) -> AgentState:
    context_prompt = build_context_prompt(state)
    try:
        result = await structured_llm.ainvoke(
            [
                SystemMessage(content=SYSTEM_PROMPT + "\n최종 검토 결과를 ReviewResult 형식으로 반환하라."),
                HumanMessage(content=context_prompt),
                *state.get("messages", []),
            ]
        )
        return {"review_result": result.model_dump(), "current_step": "review_completed"}
    except ValidationError as exc:
        next_retry = state.get("retry_count", 0) + 1
        if next_retry >= 3:
            return {"current_step": "error", "retry_count": next_retry}
        return {
            "messages": [HumanMessage(content=f"형식 오류: {str(exc)} 다시 생성하라.")],
            "current_step": "finalize_retry",
            "retry_count": next_retry,
        }

# 도구 노드 초기화
tool_node = ToolNode(ELECTRIC_TOOLS)

def route_after_finalize(state: AgentState) -> str:
    """조건부 라우팅 판단 함수: 위반 사항 유무에 따라 다음 노드 결정"""
    if state.get("current_step") == "finalize_retry":
        return "retry_finalize"
    
    review_result = state.get("review_result", {})
    if review_result.get("is_violation") and len(review_result.get("violations", [])) > 0:
        return "modify"
    
    return "end"

def compile_electric_graph():
    workflow = StateGraph(AgentState)
    
    # 노드 등록
    workflow.add_node("mapping", mapping_node)
    workflow.add_node("agent", agent_node)
    workflow.add_node("tools", tool_node)
    workflow.add_node("finalize", finalize_node)
    workflow.add_node("modification", modification_node)
    
    # 그래프 연결
    workflow.add_edge(START, "mapping")
    workflow.add_edge("mapping", "agent")
    
    # 도구 호출 조건부 라우팅
    workflow.add_conditional_edges(
        "agent", 
        tools_condition, 
        {"tools": "tools", "__end__": "finalize"}
    )
    workflow.add_edge("tools", "agent")
    
    # 수정 노드 진입 조건부 라우팅
    workflow.add_conditional_edges(
        "finalize",
        route_after_finalize,
        {"retry_finalize": "finalize", "modify": "modification", "end": END}
    )
    workflow.add_edge("modification", END)
    
    return workflow.compile()

electric_graph = compile_electric_graph()