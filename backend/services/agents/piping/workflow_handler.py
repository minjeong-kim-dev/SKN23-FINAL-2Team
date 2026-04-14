"""
File    : backend/services/agents/piping/workflow_handler.py
Author  : 송주엽
Create  : 2026-04-09
Description : PIPING_SUB_AGENT_TOOLS 스키마 기반 툴 호출 처리 및 서브 에이전트 연동

Modification History :
    - 2026-04-09 (송주엽) : 서브 에이전트 연동 워크플로우 통제 로직 초기 작성
    - 2026-04-14 (송주엽) : 생성자 인자 통일(session, config) 및 route 메서드 추가
"""

import json
import logging
from typing import Dict, Any

from backend.services.agents.piping.sub.mapping import MappingAgent
from backend.services.agents.piping.sub.query import QueryAgent
from backend.services.agents.piping.sub.review.parser import ParserAgent
from backend.services.agents.piping.sub.review.compliance import ComplianceAgent
from backend.services.agents.piping.sub.review.report import ReportAgent
from backend.services.agents.piping.sub.review.revision import RevisionAgent
from backend.services.agents.piping.sub.action import ActionAgent

class PipingWorkflowHandler:
    def __init__(self, session, config):
        """인자명을 PipingAgent와 동일하게 (session, config)로 통일"""
        self.session = session
        self.config = config
        
        self.mapping_agent = MappingAgent(session, config)
        self.query_agent = QueryAgent(session) 
        self.parser_agent = ParserAgent()
        self.compliance_agent = ComplianceAgent(config) 
        self.report_agent = ReportAgent()
        self.revision_agent = RevisionAgent()
        self.action_agent = ActionAgent()

    async def route(self, intent: str, message: str, context: Dict[str, Any]):
        """의도(intent)에 따라 적절한 파이프라인으로 라우팅"""
        logging.info(f"[WorkflowHandler] Routing intent: {intent}")

        if intent == "query":
            tool_calls = [self._create_mock_tool_call("call_query_agent", {"query": message})]
            return await self.handle_tool_calls(tool_calls)

        elif intent == "review":
            target_id = context.get("current_drawing_id", "default_id")
            spec_context = "KDS 31 00 00 기계설비공사 일반사항" 
            layout_data = context.get("raw_layout_data", "{}")
            
            args = {
                "target_id": target_id,
                "spec_context": spec_context,
                "layout_data": layout_data
            }
            tool_calls = [self._create_mock_tool_call("call_review_agent", args)]
            return await self.handle_tool_calls(tool_calls)

        elif intent == "action":
            modifications = json.dumps(context.get("pending_fixes", []))
            tool_calls = [self._create_mock_tool_call("call_action_agent", {"modifications": modifications})]
            return await self.handle_tool_calls(tool_calls)

        return {"error": "Unknown intent", "intent": intent}

    def _create_mock_tool_call(self, name: str, args: dict):
        class MockFunction:
            def __init__(self, n, a):
                self.name = n
                self.arguments = json.dumps(a)
        class MockCall:
            def __init__(self, n, a):
                self.function = MockFunction(n, a)
        return MockCall(name, args)

    async def handle_tool_calls(self, tool_calls: list) -> list:
        final_actions = []

        for call in tool_calls:
            func_name = call.function.name
            args = json.loads(call.function.arguments)

            if func_name == "call_mapping_agent":
                result = self.mapping_agent.execute(args.get("layout_data"))
                final_actions.append({"agent": "mapping", "result": result})

            elif func_name == "call_query_agent":
                result = self.query_agent.execute(args.get("query"))
                final_actions.append({"agent": "query", "result": result})

            elif func_name == "call_review_agent":
                target_id = args.get("target_id")
                spec_context = args.get("spec_context")
                raw_layout = args.get("layout_data")

                parsed = self.parser_agent.parse(raw_layout)
                layout_str = json.dumps(parsed, ensure_ascii=False)

                violations = self.compliance_agent.check_compliance(target_id, spec_context, layout_str)
                report = self.report_agent.generate(violations, drawing_id=target_id)

                current_layout = {
                    el["id"]: el.get("position", {})
                    for el in parsed.get("elements", [])
                }
                fixes = self.revision_agent.calculate_fix(violations, current_layout)

                final_actions.append({
                    "agent": "review",
                    "result": {"report": report, "fixes": fixes},
                })

            elif func_name == "call_action_agent":
                modifications = json.loads(args.get("modifications", "[]"))
                result = self.action_agent.generate_command(modifications)
                final_actions.append({"agent": "action", "result": result})

        return final_actions