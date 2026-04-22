"""
File    : backend/services/agents/electric/workflow_handler.py
Author  : 김지우
Description : 대화형 전기 에이전트 엔트리 포인트 및 세션 관리
"""
import logging
from typing import Dict, Any
from langchain_core.messages import HumanMessage

from backend.services.agents.electric.state_manager import RedisStateManager
from backend.services.agents.electric.audit_logger import SystemAuditLogger
from backend.services.agents.electric.graph import electric_agent_graph
from backend.services.agents.electric.sub.modification.solver import SolverAgent

logger = logging.getLogger(__name__)

class ElectricWorkflowHandler:
    def __init__(self, session_id: str):
        self.session_id = session_id
        self.state_manager = RedisStateManager()
        self.audit_logger = SystemAuditLogger()
        self.solver_agent = SolverAgent()

    async def chat_with_agent(self, user_input: str) -> Dict[str, Any]:
        """
        클라이언트(React/WPF)로부터 자유 질의나 명령을 받아 에이전트를 실행합니다.
        """
        # 1. Redis에서 현재 상태와 대화 이력 가져오기
        state = await self.state_manager.get_state(self.session_id)
        
        # 2. 사용자의 새 메시지 래핑
        new_message = HumanMessage(content=user_input)
        
        # 3. LangGraph 실행 (입력된 메시지를 State에 추가하여 실행)
        # LLM은 과거 이력 + 새로운 질문을 보고 대화할지 툴을 쓸지 스스로 판단합니다.
        result_state = await electric_agent_graph.ainvoke(
            {"messages": [new_message]}, 
            config={"configurable": {"thread_id": self.session_id}}
        )
        
        # 4. LLM의 최종 응답 추출
        final_message = result_state["messages"][-1].content
        
        # 5. (옵션) LLM이 대화 중 도면 수정(ActionCommand)을 결정했다면 C# 명령어 추출
        cad_commands = []
        if result_state.get("proposed_actions"):
            cad_commands = self.solver_agent.generate_cad_commands(result_state["proposed_actions"])
        
        # 6. 변경된 상태(State) Redis 저장 (대화 기록 포함)
        await self.state_manager.redis.setex(
            name=self.state_manager._get_key(self.session_id),
            time=self.state_manager.ttl_seconds,
            value=result_state.model_dump_json()
        )
        
        # 7. 클라이언트(C# / UI)로 반환
        return {
            "status": "success",
            "reply": final_message,        # 챗봇의 친절한 답변 (예: "색상을 빨강으로 변경했습니다.")
            "cad_commands": cad_commands   # C# 플러그인이 즉시 실행할 JSON 커맨드
        }