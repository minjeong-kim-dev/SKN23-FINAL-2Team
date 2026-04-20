"""
File    : services/agents/electric/workflow_handler.py
Author  : 김지우
Create  : 2026-04-07
Description : ELECTRIC_SUB_AGENT_TOOLS 스키마 기반 툴 호출 처리 및 컨텍스트 주입 로직

Modification History :
    - 2026-04-07 (김지우) : 초기 워크플로우 핸들러 작성
    - 2026-04-14 (김지우) : 서브 에이전트 파라미터 불일치 해결 및 상태(State) 주입 로직 고도화
    - 2026-04-20 (김지우) : WorkflowPhase(상태) 기반 전기 에이전트 워크플로우 제어기
"""

import json
import logging
from typing import Any, Dict

from backend.services.agents.electric.state_manager import RedisStateManager
from backend.services.agents.electric.audit_logger import SystemAuditLogger
from backend.services.agents.electric.schemas import WorkflowPhase

# ✨ 수정된 임포트 경로 반영 확인 완료
from backend.services.agents.electric.sub.mapping import MappingAgent
from backend.services.agents.electric.sub.retrieval.search import SearchAgent
from backend.services.agents.electric.sub.law.interpreter import InterpreterAgent
from backend.services.agents.electric.sub.law.evaluator import EvaluatorAgent
from backend.services.agents.electric.sub.modification.planner import PlannerAgent
from backend.services.agents.electric.sub.modification.solver import SolverAgent
from backend.services.agents.electric.sub.drawing import DrawingAgent

logger = logging.getLogger(__name__)

class ElectricWorkflowHandler:
    def __init__(self, db_conn, llm_client, session_id: str):
        self.session_id = session_id
        self.state_manager = RedisStateManager()
        self.audit_logger = SystemAuditLogger()
        
        # 에이전트 인스턴스 초기화
        self.mapping_agent = MappingAgent()
        self.search_agent = SearchAgent(db_conn)
        self.interpreter_agent = InterpreterAgent() 
        self.evaluator_agent = EvaluatorAgent()     
        self.planner_agent = PlannerAgent()         
        self.solver_agent = SolverAgent()           # ✨ 정확히 등록됨
        self.drawing_agent = DrawingAgent()

    async def execute_phase(self, phase: WorkflowPhase, **kwargs) -> Dict[str, Any]:
        state = await self.state_manager.get_state(self.session_id)
        
        try:
            if phase == WorkflowPhase.MAPPED:
                mapped_data = await self.mapping_agent.execute(state.raw_drawing_data)
                state = await self.state_manager.transition_state(self.session_id, phase, mapped_entities=mapped_data)
                self.audit_logger.record_transition(state, phase, "Entities mapped.")

            elif phase == WorkflowPhase.RETRIEVED:
                query = kwargs.get('query', '전기설비 이격거리 규정')
                retrieved_docs = await self.search_agent.execute(query, org_id=state.org_id)
                state = await self.state_manager.transition_state(self.session_id, phase, retrieved_docs=retrieved_docs)

            elif phase == WorkflowPhase.INTERPRETED:
                regulations_context = json.dumps(state.retrieved_docs, ensure_ascii=False)
                interpreted_rules = await self.interpreter_agent.analyze(regulations_context)
                state = await self.state_manager.transition_state(self.session_id, phase, interpreted_rules=interpreted_rules)

            elif phase == WorkflowPhase.EVALUATED:
                violations = self.evaluator_agent.check(state.mapped_entities, getattr(state, 'interpreted_rules', []))
                state = await self.state_manager.transition_state(self.session_id, phase, violations=violations)
                
            elif phase == WorkflowPhase.PLANNED:
                plans = await self.planner_agent.plan(state.violations, state.mapped_entities)
                state = await self.state_manager.transition_state(self.session_id, phase, proposed_fixes=plans)

            elif phase == WorkflowPhase.PENDING_APPROVAL:
                state = await self.state_manager.transition_state(self.session_id, phase)
                self.audit_logger.record_transition(state, phase, "Waiting for user approval.")

            elif phase == WorkflowPhase.SOLVED:
                # ✨ 수정: self.modification_agent -> self.solver_agent
                # ✨ 수정: solve_coordinates -> solve (SolverAgent 스펙 준수)
                approved_fixes = kwargs.get('approved_fixes', state.proposed_fixes)
                
                # Solver는 '승인된 계획', '위반 내역', '기존 설비 데이터'가 모두 필요합니다.
                equipments = state.mapped_entities[0].get("equipments", {}) if state.mapped_entities else {}
                solved_data = self.solver_agent.solve(approved_fixes, state.violations, equipments)
                
                state = await self.state_manager.transition_state(
                    self.session_id, phase, final_coordinates=solved_data
                )
                self.audit_logger.record_transition(state, phase, "Final coordinates calculated.")

            elif phase == WorkflowPhase.COMPLETED:
                # 최종 CAD 명령어 생성
                commands = self.drawing_agent.generate_command(getattr(state, 'final_coordinates', []))
                state = await self.state_manager.transition_state(self.session_id, phase)
                self.audit_logger.record_transition(state, phase, "Analysis and modification completed.")
                
                return {"status": "success", "commands": commands}

            return {"status": "progressing", "current_phase": state.current_phase.value}

        except Exception as e:
            logger.error(f"Error in {phase.value}: {str(e)}")
            self.audit_logger.record_transition(state, phase, f"FAILED: {str(e)}")
            raise