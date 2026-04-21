"""
File    : backend/services/agents/electric/electric_agent.py
Author  : 김지우
Create  : 2026-04-07
Description : 전기 도메인 에이전트 메인 컨트롤러 (FastAPI 및 LangGraph 연결점)

Modification History :
    - 2026-04-06 (김지우) : 초기 구조 생성
    - 2026-04-13 (양창일) : 도메인별 review 설정 연동용 라벨 정리
    - 2026-04-20 (김지우) : Pydantic State 기반 LangGraph 실행 로직 및 S3/Redis 연동 완료
"""

import logging
from typing import Any, Dict, Optional

from backend.services.agents.base import BaseAgent
from backend.services.agents.electric.graph import electric_agent_graph
from backend.services.agents.electric.schemas import ElectricAgentState, WorkflowPhase
from backend.services.agents.electric.state_manager import RedisStateManager
from backend.services.graph.nodes.electric_review_node import query_node

logger = logging.getLogger(__name__)

class ElectricAgent(BaseAgent):
    domain = "elec"
    review_label = "electrical review"

    def __init__(self):
        super().__init__()
        self.state_manager = RedisStateManager()

    async def run_audit(
        self, 
        session_id: str, 
        org_id: str, 
        device_id: str, 
        raw_drawing_data: Dict[str, Any], # FastAPI가 받은 원본 데이터
        user_request: Optional[str] = None
    ) -> Dict[str, Any]:
        """FastAPI 라우터로부터 요청을 받아 전기 도면 검토 워크플로우를 실행합니다."""
        logger.info(f"[{session_id}] Starting Electric Audit for Org: {org_id}")

        try:
            # 1. 초기 상태(Initial State) 딕셔너리 생성
            # ✨ LangGraph는 스키마(schemas.py)에 명시된 키를 정확히 요구합니다.
            initial_state_dict = {
                "session_id": session_id,
                "org_id": org_id,
                "device_id": device_id,
                "current_phase": WorkflowPhase.INIT,
                "raw_drawing_data_path": f"s3://{org_id}/{device_id}/cad/raw/{session_id}.json", 
                "user_query": user_request or "KEC 규정에 따른 전기 설비 배치 검토를 수행해줘."
            }
            
            # Redis에 상태 저장 (딕셔너리를 Pydantic 모델로 변환하여 저장)
            initial_state_model = ElectricAgentState(**initial_state_dict)
            await self.state_manager.set_state(session_id, initial_state_model)

            # 2. LangGraph 워크플로우 실행
            # ✨ 딕셔너리를 그대로 ainvoke에 넘겨주어 키 누락 에러 방지
            final_output = await electric_agent_graph.ainvoke(initial_state_dict)
            
            return {
                "status": "success",
                "session_id": session_id,
                "current_phase": final_output.get("current_phase"),
                "review_result": {
                    "violations": final_output.get("violations", []),
                    "proposed_fixes": final_output.get("proposed_fixes", [])
                },
                "message": "검토가 완료되었습니다. 사용자의 승인을 기다립니다."
            }
        except Exception as e:
            logger.error(f"[{session_id}] ElectricAgent 실행 중 치명적 오류: {str(e)}")
            return {
                "status": "error",
                "session_id": session_id,
                "reason": str(e),
                "message": "검토 중 오류가 발생했습니다. 시스템 로그를 확인하세요."
            }

    async def chat_with_agent(self, session_id: str, query: str) -> Dict[str, Any]:
        """감사 결과가 나온 상태에서 사용자와 대화합니다."""
        logger.info(f"[{session_id}] Chat Query: {query}")

        state = await self.state_manager.get_state(session_id)
        if not state:
            return {"status": "error", "message": "세션 정보를 찾을 수 없습니다. 먼저 감사를 실행하세요."}

        state.user_query = query
        result = await query_node(state)
        ai_response = result["ai_response"]
        
        state.ai_response = ai_response
        state.chat_history.append({"role": "user", "content": query})
        state.chat_history.append({"role": "assistant", "content": ai_response})
        
        await self.state_manager.set_state(session_id, state)
        
        return {
            "status": "success",
            "answer": ai_response,
            "session_id": session_id
        }

    async def apply_fixes(self, session_id: str) -> Dict[str, Any]:
        """사용자 승인 후 최종 CAD 명령을 생성하는 단계"""
        state = await self.state_manager.get_state(session_id)
        if state.current_phase != WorkflowPhase.PENDING_APPROVAL:
            return {"status": "error", "message": "승인 가능한 상태가 아닙니다."}
        
        return {"status": "completed", "commands": "..."}