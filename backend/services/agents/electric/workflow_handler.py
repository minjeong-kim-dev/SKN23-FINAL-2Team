"""
File    : backend/services/agents/electric/workflow_handler.py
Author  : 김지우
Create  : 2026-04-23
Description : ELECTRIC_SUB_AGENT_TOOLS 스키마 기반 툴 호출 처리 및 서브 에이전트 연동
"""

import json
import logging
from typing import Dict, Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.services.agents.electric.sub.query import QueryAgent
from backend.services.agents.electric.sub.review.parser import ParserAgent
from backend.services.agents.electric.sub.review.compliance import ComplianceAgent
from backend.services.agents.electric.sub.review.report import ReportAgent
from backend.services.agents.electric.sub.review.revision import RevisionAgent
from backend.services.agents.electric.sub.action import ActionAgent

_KEC_FALLBACK_SPEC = """\
[전기설비기술기준(KEC) 핵심 기준 — RAG 조회 실패 시 폴백]
1. 저압 전선 허용 전류 (KEC 212.4)
   - 1.5SQ: 최대 15A / 2.5SQ: 최대 20A / 4SQ: 최대 27A / 6SQ: 최대 34A
   - 10SQ: 최대 46A / 16SQ: 최대 62A / 25SQ: 최대 82A / 35SQ: 최대 99A
2. 전압강하 한도 (KEC 232.29)
   - 저압 간선: 인입점 기준 최대 2% (220V계통 = 4.4V, 380V계통 = 7.6V)
   - 분기회로: 간선 말단 기준 최대 2% (총 4% 이내)
3. 상 색상 기준 (KEC 121.2)
   - L1(R상): 갈색/적색, L2(S상): 흑색, L3(T상): 회색, N(중성): 청색, PE(보호): 황녹색
4. 차단기 용량 (KEC 212.5)
   - 전선 허용전류의 100% 이하 (과부하 보호), 정격전류 125% 이하 권장
5. 이격거리 (KEC 232.7)
   - 저압 케이블 상호 이격: 케이블 외경의 0.5배 이상
   - 가압부 이격: 최소 50mm (저압 기준)
6. 접지선 굵기 (KEC 142.4)
   - 주 접지 보호도체: 상도체 면적에 따라 결정 (상도체 16SQ 이하 → 접지 16SQ 이상)
"""

class ElectricWorkflowHandler:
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
                    domain="electric",
                )
                logging.info(
                    "[ElectricDebug] call_query_agent chunks=%s",
                    len(result) if isinstance(result, list) else 0,
                )
                final_actions.append({"agent": "query", "result": result})

            # ── call_review_agent ─────────────────────────────────────────
            elif func_name == "call_review_agent":
                target_id = args.get("target_id", "ALL")
                raw_layout = context.get("raw_layout_data", "{}")

                # 1. 도면 파싱 (C# 엔티티 형식 → 정규화)
                parsed = self.parser_agent.parse(
                    raw_layout,
                    mapping_table=context.get("mapping_table"),
                )
                elements = parsed.get("elements", [])

                if not elements:
                    logging.warning(
                        "[WorkflowHandler] 파싱된 전기 요소 없음 — "
                        "drawing_data에 'entities' 키가 있는지 확인하세요."
                    )

                effective_target = target_id
                if target_id == "ALL":
                    effective_target = (
                        elements[0]["id"] if elements
                        else context.get("current_drawing_id", "UNKNOWN")
                    )

                # 3. 시방서 RAG 검색
                rag_results = await self.query_agent.execute(
                    f"{effective_target} 전기 설비 기준",
                    spec_guid=context.get("spec_guid"),
                    org_id=context.get("org_id"),
                    domain="electric",
                    limit=3,
                )
                spec_context = "\n".join(
                    r["content"] for r in rag_results if r.get("content")
                )
                if not spec_context:
                    logging.warning(
                        "[WorkflowHandler] spec_context RAG 결과 없음 "
                        "(target_id=%s). KEC 기본 기준으로 대체합니다.",
                        effective_target,
                    )
                    spec_context = _KEC_FALLBACK_SPEC

                # 4. 규정 검증
                violations = await self.compliance_agent.check_compliance_parsed(
                    effective_target, spec_context, parsed
                )

                # 5. 리포트 생성
                report = self.report_agent.generate(
                    violations, drawing_id=context.get("current_drawing_id", "")
                )

                # 6. 수정 대안 계산
                current_layout = {
                    el["id"]: el.get("position", {})
                    for el in elements
                }
                fixes = self.revision_agent.calculate_fix(violations, current_layout)

                logging.info(
                    "[ElectricDebug] call_review_agent report_items=%s fixes=%s",
                    len((report or {}).get("items") or []),
                    len(fixes or []),
                )
                final_actions.append({
                    "agent": "review",
                    "result": {
                        "report": report,
                        "fixes": fixes,
                        "rag_references": rag_results,
                    },
                })

            # ── call_action_agent ─────────────────────────────────────────
            elif func_name == "call_action_agent":
                result = await self.action_agent.analyze_and_fix(context, domain="elec")
                fixes = (result or {}).get("fixes") or []
                logging.info(
                    "[ElectricDebug] call_action_agent fixes=%d sample_handles=%s",
                    len(fixes),
                    [f.get("handle") for f in fixes[:5]],
                )
                final_actions.append({"agent": "action", "result": result})

            # ── get_cad_entity_info ───────────────────────────────────────
            elif func_name == "get_cad_entity_info":
                from backend.services.agents.common.tools.common_tools import get_cad_entity_info_tool
                import json as _json
                handle = args.get("handle", "")
                raw_layout = context.get("raw_layout_data", "{}")
                if isinstance(raw_layout, dict):
                    drawing_data_str = _json.dumps(raw_layout, ensure_ascii=False)
                else:
                    drawing_data_str = raw_layout or "{}"
                result_str = get_cad_entity_info_tool.invoke({"handle": handle, "drawing_data": drawing_data_str})
                final_actions.append({"agent": "cad_info", "result": result_str})

        return final_actions