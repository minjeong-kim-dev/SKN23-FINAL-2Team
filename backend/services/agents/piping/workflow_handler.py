"""
File    : backend/services/agents/piping/workflow_handler.py
Author  : 송주엽
Create  : 2026-04-09
Description : PIPING_SUB_AGENT_TOOLS 스키마 기반 툴 호출 처리 및 서브 에이전트 연동

Modification History :
    - 2026-04-09 (송주엽) : 서브 에이전트 연동 워크플로우 통제 로직 초기 작성
"""

import json

from backend.services.agents.piping.sub.mapping import MappingAgent
from backend.services.agents.piping.sub.query import QueryAgent
from backend.services.agents.piping.sub.review.parser import ParserAgent
from backend.services.agents.piping.sub.review.compliance import ComplianceAgent
from backend.services.agents.piping.sub.review.report import ReportAgent
from backend.services.agents.piping.sub.review.revision import RevisionAgent
from backend.services.agents.piping.sub.action import ActionAgent


class PipingWorkflowHandler:
    def __init__(self, db_conn, llm_client):
        self.mapping_agent = MappingAgent()
        self.query_agent = QueryAgent(db_conn)
        self.parser_agent = ParserAgent()
        self.compliance_agent = ComplianceAgent(llm_client)
        self.report_agent = ReportAgent()
        self.revision_agent = RevisionAgent()
        self.action_agent = ActionAgent()

    def handle_tool_calls(self, tool_calls: list) -> list:
        final_actions = []

        for call in tool_calls:
            func_name = call.function.name
            args = json.loads(call.function.arguments)

            # 1. 매핑 에이전트: 배관 도면 좌표 및 토폴로지 파싱
            if func_name == "call_mapping_agent":
                result = self.mapping_agent.execute(args.get("layout_data"))
                final_actions.append({"agent": "mapping", "result": result})

            # 2. 쿼리 에이전트: RAG 기반 배관 시방서 검색
            elif func_name == "call_query_agent":
                result = self.query_agent.execute(args.get("query"))
                final_actions.append({"agent": "query", "result": result})

            # 3. 리뷰 에이전트: 파싱 → 검증 → 리포트 → 수정 계산 파이프라인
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
                    "result": {
                        "report": report,
                        "fixes": fixes,
                    },
                })

            # 4. 액션 에이전트: 수정 결과를 C# 제어 명령으로 직렬화
            elif func_name == "call_action_agent":
                modifications = json.loads(args.get("modifications", "[]"))
                result = self.action_agent.generate_command(modifications)
                final_actions.append({"agent": "action", "result": result})

        return final_actions
