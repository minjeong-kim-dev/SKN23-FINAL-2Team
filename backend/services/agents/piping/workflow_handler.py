"""
File    : backend/services/agents/piping/workflow_handler.py
Author  : 송주엽
Create  : 2026-04-09
Description : PIPING_SUB_AGENT_TOOLS 스키마 기반 툴 호출 처리 및 서브 에이전트 연동

Modification History :
    - 2026-04-09 (송주엽) : 서브 에이전트 연동 워크플로우 통제 로직 초기 작성
    - 2026-04-14 (송주엽) : 생성자 인자 통일(session, db) 및 async 처리,
                            QueryAgent/ComplianceAgent를 vector_service/llm_service 기반으로 수정
"""

import json
import logging
from typing import Dict, Any

from sqlalchemy.orm import Session

from backend.services.agents.piping.sub.query import QueryAgent
from backend.services.agents.piping.sub.review.parser import ParserAgent
from backend.services.agents.piping.sub.review.compliance import ComplianceAgent
from backend.services.agents.piping.sub.review.report import ReportAgent
from backend.services.agents.piping.sub.review.revision import RevisionAgent
from backend.services.agents.piping.sub.action import ActionAgent


class PipingWorkflowHandler:
    def __init__(self, session, db: Session):
        """
        session : 채팅 세션 컨텍스트 (org_id, current_drawing_id 등 포함)
        db      : SQLAlchemy Session (vector_service 검색용)
        """
        self.session = session
        self.db = db

        self.query_agent = QueryAgent(db)
        self.parser_agent = ParserAgent()
        self.compliance_agent = ComplianceAgent()
        self.report_agent = ReportAgent()
        self.revision_agent = RevisionAgent()
        self.action_agent = ActionAgent()

    async def handle_tool_calls(
        self, tool_calls: list, context: Dict[str, Any]
    ) -> list:
        final_actions = []

        for call in tool_calls:
            func_name = call["function"]["name"]
            args = json.loads(call["function"]["arguments"])

            if func_name == "call_query_agent":
                spec_guid = context.get("spec_guid")
                org_id = context.get("org_id")
                result = await self.query_agent.execute(
                    args.get("query", ""),
                    spec_guid=spec_guid,
                    org_id=org_id,
                    domain="piping",
                )
                final_actions.append({"agent": "query", "result": result})

            elif func_name == "call_review_agent":
                target_id = args.get("target_id")
                raw_layout = args.get("layout_data", "{}")

                # 1. 도면 파싱
                parsed = self.parser_agent.parse(raw_layout, mapping_table=context.get("mapping_table"))
                layout_str = json.dumps(parsed, ensure_ascii=False)

                # 2. 시방서 RAG 검색
                rag_results = await self.query_agent.execute(
                    f"{target_id} 배관 설비 기준",
                    spec_guid=context.get("spec_guid"),
                    org_id=context.get("org_id"),
                    domain="piping",
                    limit=3,
                )
                spec_context = "\n".join(r["content"] for r in rag_results) if rag_results else ""
                if not spec_context:
                    logging.warning(
                        f"[WorkflowHandler] spec_context RAG 결과 없음 (target_id={target_id}). "
                        "compliance 검증을 건너뜁니다."
                    )

                # 3. 규정 검증 (spec_context 없으면 건너뜀)
                violations = (
                    await self.compliance_agent.check_compliance(target_id, spec_context, layout_str)
                    if spec_context
                    else []
                )

                # 4. 리포트 생성
                report = self.report_agent.generate(violations, drawing_id=target_id)

                # 5. 수정 대안 계산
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
                raw = args.get("modifications")
                if raw:
                    modifications = json.loads(raw)
                else:
                    # LLM이 modifications를 제공하지 않으면 context의 pending_fixes 사용
                    modifications = [
                        {
                            "equipment_id": f["equipment_id"],
                            "proposed_fix": f["proposed_fix"],
                        }
                        for f in (context.get("pending_fixes") or [])
                        if f.get("proposed_fix")
                    ]
                result = self.action_agent.generate_command(modifications)
                final_actions.append({"agent": "action", "result": result})

        return final_actions
