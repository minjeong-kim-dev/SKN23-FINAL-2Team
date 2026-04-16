"""
File    : backend/services/agents/architecture/workflow_handler.py
Author  : 김다빈
WBS     : AI-05 (건축 도메인 에이전트)
Create  : 2026-04-15

Description :
    ARCH_SUB_AGENT_TOOLS 스키마 기반 툴 호출 처리 및 서브 에이전트 연동.

    call_query_agent  → QueryAgent (RAG 검색)
    call_review_agent → Parser → (사전 청크 주입) → Compliance → Revision → Report
    call_action_agent → ActionAgent (C# 명령 직렬화)

    사전 청크 주입:
        document_chunks 테이블의 category="dictionary" 청크를 직접 조회하여
        spec_context 앞에 합칩니다. 임베딩 검색 없이 전체 사전을 주입하므로
        비표준 레이어/블록명도 ComplianceAgent가 올바르게 해석합니다.

Modification History :
    - 2026-04-15 (김다빈) : 초기 구현
    - 2026-04-15 (김다빈) : 사전 청크(category=dictionary) 주입 추가
"""

import json
import logging
from typing import Any

from sqlalchemy.orm import Session

from backend.services.agents.architecture.sub.query import QueryAgent
from backend.services.agents.architecture.sub.review.parser import ArchParserAgent
from backend.services.agents.architecture.sub.review.compliance import ComplianceAgent
from backend.services.agents.architecture.sub.review.report import ReportAgent
from backend.services.agents.architecture.sub.review.revision import RevisionAgent
from backend.services.agents.architecture.sub.action import ActionAgent
from backend.services import vector_service


class ArchWorkflowHandler:
    def __init__(self, session: dict[str, Any], db: Session):
        """
        session : 에이전트 컨텍스트 (org_id, spec_guid, drawing_data 등)
        db      : SQLAlchemy Session (vector_service 검색용)
        """
        self.session = session
        self.db = db

        self.query_agent      = QueryAgent(db)
        self.parser_agent     = ArchParserAgent()
        self.compliance_agent = ComplianceAgent()
        self.report_agent     = ReportAgent()
        self.revision_agent   = RevisionAgent()
        self.action_agent     = ActionAgent()

    async def handle_tool_calls(
        self, tool_calls: list, context: dict[str, Any]
    ) -> list:
        final_actions = []

        for call in tool_calls:
            func_name = call["function"]["name"]
            args = json.loads(call["function"]["arguments"])

            if func_name == "call_query_agent":
                result = await self.query_agent.execute(
                    args.get("query", ""),
                    spec_guid=context.get("spec_guid"),
                    org_id=context.get("org_id"),
                    domain="arch",
                )
                final_actions.append({"agent": "query", "result": result})

            elif func_name == "call_review_agent":
                focus_area    = args.get("focus_area", "")
                spec_context  = args.get("spec_context", "")
                drawing_data  = context.get("drawing_data") or {}

                # 1. 도면 파싱 (CadEntity → ArchDrawingContext)
                drawing_ctx = self.parser_agent.parse(drawing_data)

                # 2. spec_context 없으면 내부에서 RAG 수행
                if not spec_context:
                    query = f"건축법 {focus_area} 기준" if focus_area else "건축법 시행령 방화구획 복도 계단 위반 기준"
                    rag_results = await self.query_agent.execute(
                        query,
                        spec_guid=context.get("spec_guid"),
                        org_id=context.get("org_id"),
                        domain="arch",
                        limit=5,
                    )
                    spec_context = "\n\n".join(r["content"] for r in rag_results)
                    if not spec_context:
                        logging.warning("[ArchWorkflowHandler] RAG 결과 없음 — compliance 건너뜀")

                # 3. 사전 청크 주입 (레이어/블록명 사전 → 비표준 명칭 해석 지원)
                #    category="dictionary" 청크를 직접 조회하여 spec_context 앞에 합칩니다.
                #    임베딩 검색 없이 전체 사전을 항상 주입하므로 누락이 없습니다.
                try:
                    dict_chunks = vector_service.get_dictionary_chunks(self.db, domain="arch")
                    if dict_chunks:
                        dict_context = "\n\n".join(c.content for c in dict_chunks)
                        spec_context = (
                            "[레이어/블록명 사전]\n"
                            + dict_context
                            + "\n\n---\n\n[건축법 법규]\n"
                            + spec_context
                        )
                        logging.info(
                            "[ArchWorkflowHandler] 사전 청크 %d개 주입 완료", len(dict_chunks)
                        )
                except Exception as e:
                    logging.warning("[ArchWorkflowHandler] 사전 청크 조회 실패 (계속 진행): %s", e)

                # 4. 규정 검증
                violations = (
                    await self.compliance_agent.check_compliance(
                        drawing_ctx, spec_context, focus_area
                    )
                    if spec_context
                    else []
                )

                # 5. 리포트 생성
                report = self.report_agent.generate(violations, focus_area=focus_area)

                # 6. 수정 대안 계산
                fixes = self.revision_agent.calculate_fix(violations)

                final_actions.append({
                    "agent": "review",
                    "result": {"report": report, "fixes": fixes},
                })

            elif func_name == "call_action_agent":
                raw = args.get("modifications")
                if raw:
                    try:
                        modifications = json.loads(raw)
                    except Exception:
                        modifications = []
                else:
                    modifications = list(context.get("pending_fixes") or [])

                result = self.action_agent.generate_command(modifications)
                final_actions.append({"agent": "action", "result": result})

        return final_actions
