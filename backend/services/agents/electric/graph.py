"""
File    : backend/services/agents/electric/graph.py
Author  : 김지우
Description : LangGraph 기반 전기 에이전트 상태 머신 (S3/Redis 연동)
"""

from typing import Annotated, Dict, Union
from langgraph.graph import StateGraph, END
from backend.services.agents.electric.schemas import ElectricAgentState, WorkflowPhase
from backend.services.agents.electric.state_manager import RedisStateManager
from backend.services.agents.electric.sub.law.interpreter import InterpreterAgent
from backend.services.agents.electric.sub.law.evaluator import EvaluatorAgent

class ElectricAgentGraph:
    def __init__(self, session_id: str):
        self.session_id = session_id
        self.state_manager = RedisStateManager()
        self.interpreter = InterpreterAgent()  # 우뇌: LLM
        self.evaluator = EvaluatorAgent()      # 좌뇌: Python
        
        # 1. StateGraph 생성 (Pydantic 모델 기반)
        self.workflow = StateGraph(ElectricAgentState)
        
        # 2. 노드 등록 (각 Phase가 하나의 독립된 함수/노드)
        self.workflow.add_node("mapping_node", self.mapping_node)
        self.workflow.add_node("law_node", self.law_node)
        self.workflow.add_node("approval_node", self.approval_node)
        
        # 3. 엣지 연결 (흐름 제어)
        self.workflow.set_entry_point("mapping_node")
        self.workflow.add_edge("mapping_node", "law_node")
        self.workflow.add_edge("law_node", "approval_node")
        self.workflow.add_edge("approval_node", END)

    # --- 노드별 로직 (Node Logic) ---

    async def mapping_node(self, state: ElectricAgentState):
        """[Phase: MAPPED] S3의 raw 데이터를 읽어와 객체 매핑 수행"""
        # Redis에서 최신 상태 로드
        current_state = await self.state_manager.get_state(self.session_id)
        
        # 실제 매핑 로직 (좌뇌)
        # mapped_data = await self.mapping_agent.execute(current_state.raw_drawing_data)
        
        # 상태 업데이트 및 Redis/S3 저장 트리거
        updated_state = await self.state_manager.transition_state(
            self.session_id, WorkflowPhase.MAPPED, mapped_entities=[...]
        )
        return updated_state.model_dump()

    async def law_node(self, state: ElectricAgentState):
        """[Phase: EVALUATED] LLM(해석) + Python(비교) 단계"""
        # 1. 우뇌(LLM): 시방서/KEC 검색 및 수치 해석 (Tool Binding 활용)
        # interpreted_rules = await self.interpreter.analyze(state)
        
        # 2. 좌뇌(Python): 실제 도면 데이터와 정밀 비교
        # violations = self.evaluator.check(state['mapped_entities'], interpreted_rules)
        
        # 3. 상태 업데이트 (이때 audit_logger로 위반 내역 기록)
        updated_state = await self.state_manager.transition_state(
            self.session_id, WorkflowPhase.EVALUATED, violations=[...]
        )
        return updated_state.model_dump()

    async def approval_node(self, state: ElectricAgentState):
        """[Phase: PENDING_APPROVAL] 사용자 승인 대기. 여기서 멈추고 S3 KMS 저장"""
        # state_manager가 PENDING_APPROVAL 상태를 감지하면 자동으로 S3에 결과 업로드
        updated_state = await self.state_manager.transition_state(
            self.session_id, WorkflowPhase.PENDING_APPROVAL
        )
        return updated_state.model_dump()