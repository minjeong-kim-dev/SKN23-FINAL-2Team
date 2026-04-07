"""
File    : services/agents/workflow_handler.py
Author  : 김지우
Create  : 2026-04-07
Description : ELECTRIC_SUB_AGENT_TOOLS 스키마 기반 툴 호출 처리 및 서브 에이전트 연동

Modification History :
    - 2026-04-07 (김지우) : 초기 워크플로우 핸들러 작성
    - 2026-04-07 (김지우) : sub 폴더 모듈 연동 및 로직 최적화
"""

import json
from services.agents.sub.mapping import MappingAgent
from services.agents.sub.search import SearchAgent
from services.agents.sub.law import LawAgent
from services.agents.sub.modification import ModificationAgent
from services.agents.sub.drawing import DrawingAgent

class ElectricWorkflowHandler:
    def __init__(self, db_conn):
        # 서브 에이전트 인스턴스 초기화
        self.mapping_agent = MappingAgent()
        self.search_agent = SearchAgent(db_conn)
        self.law_agent = LawAgent()
        self.modification_agent = ModificationAgent()
        self.drawing_agent = DrawingAgent()

    def handle_tool_calls(self, tool_calls):
        final_actions = []
        
        for call in tool_calls:
            func_name = call.function.name
            args = json.loads(call.function.arguments)
            
            # 1. 매핑 에이전트: 도면 상태 분석
            if func_name == "call_mapping_agent":
                result = self.mapping_agent.execute(args.get('layout_data'))
                final_actions.append({"agent": "mapping", "result": result})
                
            # 2. 검색 에이전트: RAG 기반 규정 검색
            elif func_name == "call_search_agent":
                result = self.search_agent.execute(args.get('query'))
                final_actions.append({"agent": "search", "result": result})

            # 3. 법률 에이전트: 규정 위반 검증
            elif func_name == "call_law_agent":
                result = self.law_agent.check_compliance(args.get('target_id'))
                final_actions.append({"agent": "law", "result": result})

            # 4. 수정 에이전트: 대안 좌표 계산
            elif func_name == "call_modification_agent":
                result = self.modification_agent.calculate_fix(args.get('violation_context'))
                final_actions.append({"agent": "modification", "result": result})

            # 5. 도면 에이전트: C# 클라이언트 제어 명령 생성
            elif func_name == "call_drawing_agent":
                result = self.drawing_agent.generate_command(args.get('command'))
                final_actions.append({"agent": "drawing", "result": result})
                
        return final_actions