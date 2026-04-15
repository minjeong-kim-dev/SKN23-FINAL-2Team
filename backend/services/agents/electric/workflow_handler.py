"""
File    : services/agents/electric/workflow_handler.py
Author  : 김지우
Create  : 2026-04-07
Description : ELECTRIC_SUB_AGENT_TOOLS 스키마 기반 툴 호출 처리 및 컨텍스트 주입 로직

Modification History :
    - 2026-04-07 (김지우) : 초기 워크플로우 핸들러 작성
    - 2026-04-14 (김지우) : 서브 에이전트 파라미터 불일치 해결 및 상태(State) 주입 로직 고도화
"""

import json
# from backend.services.agents.electric.sub.mapping import MappingAgent
from backend.services.agents.electric.sub.search import SearchAgent
from backend.services.agents.electric.sub.law import LawAgent
from backend.services.agents.electric.sub.modification import ModificationAgent
from backend.services.agents.electric.sub.drawing import DrawingAgent

class ElectricWorkflowHandler:
    def __init__(self, db_conn, llm_client, current_layout_state: dict):
        """
        :param db_conn: DB 연결 객체 (SearchAgent용)
        :param llm_client: OpenAI/vLLM 클라이언트 (Law/Modification Agent용)
        :param current_layout_state: 도면의 현재 설비 상태 (예: {"TR-01": {"x": 100, "y": 200, ...}})
        """
        # 1. 서브 에이전트 인스턴스 초기화 (필요한 의존성 주입)
        self.mapping_agent = MappingAgent()
        self.search_agent = SearchAgent(db_conn)
        self.law_agent = LawAgent(llm_client)
        self.modification_agent = ModificationAgent(llm_client)
        self.drawing_agent = DrawingAgent()
        
        # 2. 핸들러가 현재 도면의 '상태'를 기억하도록 설정
        self.current_layout_state = current_layout_state

    def handle_tool_calls(self, tool_calls):
        final_actions = []
        
        for call in tool_calls:
            func_name = call.function.name
            
            # OpenAI에서 넘어온 arguments는 JSON 문자열이므로 파싱
            try:
                args = json.loads(call.function.arguments)
            except json.JSONDecodeError:
                continue
        
            if func_name == "call_mapping_agent":
                layout_data = args.get('layout_data', '{}')
                result = self.mapping_agent.execute(layout_data)
                final_actions.append({"agent": "mapping", "result": result})
                
            elif func_name == "call_search_agent":
                query = args.get('query', '')
                result = self.search_agent.execute(query)
                final_actions.append({"agent": "search", "result": result})

            elif func_name == "call_law_agent":
                target_id = args.get('target_id')
                
                if target_id:
                    search_results = self.search_agent.execute(f"{target_id} 설치 이격거리 및 규정")
                    spec_context = "\n".join([row[0] for row in search_results]) if search_results else "관련 규정 없음"
                    
                    layout_data_dict = self.current_layout_state.get(target_id, {})
                    layout_data_str = json.dumps(layout_data_dict, ensure_ascii=False)
                    
                    result = self.law_agent.check_compliance(target_id, spec_context, layout_data_str)
                    final_actions.append({"agent": "law", "result": result})

            elif func_name == "call_modification_agent":
                violation_context_raw = args.get('violation_context', '[]')
                if isinstance(violation_context_raw, str):
                    try:
                        violations = json.loads(violation_context_raw)
                    except json.JSONDecodeError:
                        violations = []
                else:
                    violations = violation_context_raw

                result = self.modification_agent.calculate_fix(violations, self.current_layout_state)
                final_actions.append({"agent": "modification", "result": result})

            elif func_name == "call_drawing_agent":
                command_raw = args.get('command', '[]')
                if isinstance(command_raw, str):
                    try:
                        modifications = json.loads(command_raw)
                    except json.JSONDecodeError:
                        modifications = [{"proposed_fix": {"action": "MANUAL_REVIEW"}, "equipment_id": "UNKNOWN"}]
                else:
                    modifications = command_raw
                    
                result = self.drawing_agent.generate_command(modifications)
                final_actions.append({"agent": "drawing", "result": result})
                
        return final_actions