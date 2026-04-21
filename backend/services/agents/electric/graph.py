"""
File    : backend/services/agents/electric/graph.py
Author  : 김지우
Description : LangGraph 기반 전기 에이전트 상태 머신 (S3/Redis 연동)
"""

from typing import Dict, Any
from langgraph.graph import StateGraph, END
from backend.services.agents.electric.schemas import ElectricAgentState, WorkflowPhase
from backend.services.agents.electric.state_manager import RedisStateManager
from backend.services.agents.electric.sub.law.interpreter import InterpreterAgent
from backend.services.agents.electric.sub.law.evaluator import EvaluatorAgent

# 싱글톤 인스턴스화
state_manager = RedisStateManager()
interpreter = InterpreterAgent()
evaluator = EvaluatorAgent()

# --- 노드별 로직 (Node Logic) ---
async def mapping_node(state: ElectricAgentState) -> Dict[str, Any]:
    """[Phase: MAPPED] S3의 raw 데이터를 읽어와 객체 매핑 수행"""
    session_id = state.session_id # ✨ 객체 내부가 아닌 State에서 세션 ID를 꺼냅니다.
    
    # 실제 매핑 로직 위치 (현재는 더미 처리)
    mapped_data = [] 
    
    # 상태 업데이트 및 Redis/S3 저장 트리거
    await state_manager.transition_state(
        session_id, WorkflowPhase.MAPPED, mapped_entities=mapped_data
    )
    # ✨ LangGraph는 반환된 딕셔너리로 상태를 업데이트합니다.
    return {"current_phase": WorkflowPhase.MAPPED, "mapped_entities": mapped_data}


async def law_node(state: ElectricAgentState) -> Dict[str, Any]:
    """[Phase: EVALUATED] LLM(해석) + Python(비교) 단계"""
    session_id = state.session_id
    
    # 1. 우뇌(LLM) & 좌뇌(Python) 로직 위치
    violations_data = []
    
    # 상태 업데이트 
    await state_manager.transition_state(
        session_id, WorkflowPhase.EVALUATED, violations=violations_data
    )
    return {"current_phase": WorkflowPhase.EVALUATED, "violations": violations_data}


async def approval_node(state: ElectricAgentState) -> Dict[str, Any]:
    """[Phase: PENDING_APPROVAL] 사용자 승인 대기. 여기서 멈추고 S3 KMS 저장"""
    session_id = state.session_id
    
    await state_manager.transition_state(
        session_id, WorkflowPhase.PENDING_APPROVAL
    )
    return {"current_phase": WorkflowPhase.PENDING_APPROVAL}


# ==========================================
# 그래프 조립 및 컴파일 (Global)
# ==========================================
workflow = StateGraph(ElectricAgentState)

# 노드 등록
workflow.add_node("mapping_node", mapping_node)
workflow.add_node("law_node", law_node)
workflow.add_node("approval_node", approval_node)

# 엣지 연결 (흐름 제어)
workflow.set_entry_point("mapping_node")
workflow.add_edge("mapping_node", "law_node")
workflow.add_edge("law_node", "approval_node")
workflow.add_edge("approval_node", END)

# ✨ electric_agent.py에서 임포트할 수 있도록 전역으로 컴파일
electric_agent_graph = workflow.compile()