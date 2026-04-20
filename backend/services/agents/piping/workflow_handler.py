"""
File    : backend/services/agents/piping/workflow_handler.py
Author  : 송주엽
Create  : 2026-04-09
Description : PIPING_SUB_AGENT_TOOLS 스키마 기반 툴 호출 처리 및 서브 에이전트 연동

Modification History :
    - 2026-04-09 (송주엽) : 서브 에이전트 연동 워크플로우 통제 로직 초기 작성
    - 2026-04-14 (송주엽) : 생성자 인자 통일(session, db) 및 async 처리,
                            QueryAgent/ComplianceAgent를 vector_service/llm_service 기반으로 수정
    - 2026-04-15 (송주엽) : layout_data를 context.raw_layout_data로 fallback,
                            target_id="ALL" 처리, parser 출력에서 current_layout 올바르게 추출
    - 2026-04-19 (김지우) : get_cad_entity_info 툴 호출 및 결과 처리 로직 구현
"""

import json
import logging
from typing import Dict, Any

from sqlalchemy.ext.asyncio import AsyncSession
# from sqlalchemy.orm import Session (제거)

from backend.services.agents.piping.sub.query import QueryAgent
from backend.services.agents.piping.sub.review.parser import ParserAgent
from backend.services.agents.piping.sub.review.compliance import ComplianceAgent
from backend.services.agents.piping.sub.review.report import ReportAgent
from backend.services.agents.piping.sub.review.revision import RevisionAgent
from backend.services.agents.piping.sub.action import ActionAgent


class PipingWorkflowHandler:
    def __init__(self, session, db: AsyncSession):
        """
        session : 채팅 세션 컨텍스트 (org_id, current_drawing_id, raw_layout_data 등 포함)
        db      : AsyncSession (vector_service 검색용)
        """
        self.session = session
        self.db = db

        self.query_agent      = QueryAgent(db)
        self.parser_agent     = ParserAgent()
        self.compliance_agent = ComplianceAgent()
        self.report_agent     = ReportAgent()
        self.revision_agent   = RevisionAgent()
        self.action_agent     = ActionAgent()

    async def handle_tool_calls(
        self, tool_calls: list, context: Dict[str, Any]
    ) -> list:
        final_actions = []

        for call in tool_calls:
            func_name = call["function"]["name"]
            raw_args  = call["function"].get("arguments", "{}")
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except json.JSONDecodeError:
                args = {}

            # ── call_query_agent ──────────────────────────────────────────
            if func_name == "call_query_agent":
                result = await self.query_agent.execute(
                    args.get("query", ""),
                    spec_guid=context.get("spec_guid"),
                    org_id=context.get("org_id"),
                    domain="piping",
                )
                final_actions.append({"agent": "query", "result": result})

            # ── call_review_agent ─────────────────────────────────────────
            elif func_name == "call_review_agent":
                target_id = args.get("target_id", "ALL")

                # layout_data: LLM 인자 → context fallback (LLM은 spec_context·layout_data를 제공하지 않아도 됨)
                raw_layout = context.get("raw_layout_data", "{}")

                # 1. 도면 파싱 (C# 엔티티 형식 → 정규화)
                parsed = self.parser_agent.parse(
                    raw_layout,
                    mapping_table=context.get("mapping_table"),
                )
                elements = parsed.get("elements", [])

                if not elements:
                    logging.warning(
                        "[WorkflowHandler] 파싱된 요소 없음 — "
                        "drawing_data에 'entities' 키가 있는지 확인하세요."
                    )

                layout_str = json.dumps(parsed, ensure_ascii=False)

                # 2. target_id 결정: "ALL"이면 첫 번째 설비 ID, 없으면 도면 ID
                effective_target = target_id
                if target_id == "ALL":
                    effective_target = (
                        elements[0]["id"] if elements
                        else context.get("current_drawing_id", "UNKNOWN")
                    )

                # 3. 시방서 RAG 검색 (handler가 직접 수행 — LLM 제공 spec_context 불사용)
                rag_results = await self.query_agent.execute(
                    f"{effective_target} 배관 설비 기준",
                    spec_guid=context.get("spec_guid"),
                    org_id=context.get("org_id"),
                    domain="piping",
                    limit=3,
                )
                spec_context = "\n".join(
                    r["content"] for r in rag_results if r.get("content")
                )
                if not spec_context:
                    logging.warning(
                        "[WorkflowHandler] spec_context RAG 결과 없음 "
                        "(target_id=%s). compliance 검증을 건너뜁니다.",
                        effective_target,
                    )

                # 4. 규정 검증 (spec_context 없으면 건너뜀)
                violations = (
                    await self.compliance_agent.check_compliance(
                        effective_target, spec_context, layout_str
                    )
                    if spec_context
                    else []
                )

                # 5. 리포트 생성
                report = self.report_agent.generate(
                    violations, drawing_id=context.get("current_drawing_id", "")
                )

                # 6. 수정 대안 계산
                # current_layout: {element.id: element.position}
                current_layout = {
                    el["id"]: el.get("position", {})
                    for el in elements
                }
                fixes = self.revision_agent.calculate_fix(violations, current_layout)

                final_actions.append({
                    "agent": "review",
                    "result": {"report": report, "fixes": fixes},
                })

            # ── call_action_agent ─────────────────────────────────────────
            elif func_name == "call_action_agent":
                raw = args.get("modifications")
                if raw:
                    try:
                        modifications = json.loads(raw) if isinstance(raw, str) else raw
                    except json.JSONDecodeError:
                        modifications = []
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

            # ── get_cad_entity_info ───────────────────────────────────────
            elif func_name == "get_cad_entity_info":
                from backend.services.agents.common.tools.common_tools import get_cad_entity_info_tool
                handle = args.get("handle", "")
                drawing_data_str = context.get("raw_layout_data", "{}")
                # get_cad_entity_info_tool 은 LangChain @tool 이므로 .invoke 로 호출
                result_str = get_cad_entity_info_tool.invoke({"handle": handle, "drawing_data": drawing_data_str})
                final_actions.append({"agent": "cad_info", "result": result_str})

        return final_actions
