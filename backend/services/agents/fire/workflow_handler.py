"""
File    : backend/services/agents/fire/workflow_handler.py
Author  : 김민정
Create  : 2026-04-15
Modified: 2026-04-24 (Phase 7 — topology/geometry 주입, AsyncSession 전환, BaseWorkflowHandler 상속)
Description : FIRE_SUB_AGENT_TOOLS 기반 툴 호출 처리 및 서브 에이전트 연동

구형 sub-agent 메서드 호환:
    parser     : parse() 우선, 없으면 execute()
    compliance : check_compliance_parsed() 우선, 없으면 check_rules()
    revision   : calculate_fix() 우선, 없으면 suggest_fixes()
    report     : generate() 우선, 없으면 execute()
    action     : analyze_and_fix() 우선, 없으면 execute()
"""

import asyncio
import json
import logging
import re as _re
import time
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.services.agents.common.base_workflow_handler import BaseWorkflowHandler
from backend.services.agents.fire.sub.query import QueryAgent
from backend.services.agents.fire.sub.review.parser import ParserAgent
from backend.services.agents.fire.sub.review.compliance import ComplianceAgent
from backend.services.agents.fire.sub.review.report import ReportAgent
from backend.services.agents.fire.sub.review.revision import RevisionAgent
from backend.services.agents.fire.sub.action import ActionAgent
from backend.services.agents.fire.sub.topology import FireTopologyBuilder
from backend.services.agents.fire.sub.geometry import FireGeometryPreprocessor

# ── 도메인별 RAG 쿼리 ─────────────────────────────────────────────────────────
_DOMAIN_RAG: dict[str, str] = {
    "SPRINKLER": "스프링클러 헤드 이격거리 방호면적 설치 기준 NFSC 103",
    "DETECTOR":  "화재감지기 설치 기준 바닥면적 NFSC 203",
    "HYDRANT":   "소화전 설치 기준 방수압력 NFSC",
    "PUMP":      "소화펌프 토출량 양정 설치 기준",
}

_SPK_RE  = _re.compile(r"SPK|SPRIN|스프링|헤드|HEAD", _re.IGNORECASE)
_DET_RE  = _re.compile(r"FDH|DET|감지|DETECT", _re.IGNORECASE)
_HYD_RE  = _re.compile(r"HYD|소화전|HYDRANT", _re.IGNORECASE)
_PUMP_RE = _re.compile(r"PUMP|펌프|FP-", _re.IGNORECASE)


def _build_rag_query(elements: list[dict]) -> str:
    """레이어·타입 패턴으로 소방 도메인 추론 → RAG 쿼리 반환"""
    layers = " ".join(str(e.get("layer", "")) for e in elements[:80])
    types  = " ".join(str(e.get("type", "")) for e in elements[:80])
    text   = layers + " " + types
    if _SPK_RE.search(text):
        return _DOMAIN_RAG["SPRINKLER"]
    if _DET_RE.search(text):
        return _DOMAIN_RAG["DETECTOR"]
    if _HYD_RE.search(text):
        return _DOMAIN_RAG["HYDRANT"]
    if _PUMP_RE.search(text):
        return _DOMAIN_RAG["PUMP"]
    return _DOMAIN_RAG["SPRINKLER"]  # 기본 소방


class FireWorkflowHandler(BaseWorkflowHandler):
    def __init__(self, session: Any = None, db: AsyncSession = None, **kwargs):
        # 구형 호출 패턴(db=Session, session=None) 호환
        super().__init__(session or {}, db)
        self.query_agent      = QueryAgent(db)
        self.parser_agent     = ParserAgent()
        self.compliance_agent = ComplianceAgent()
        self.report_agent     = ReportAgent()
        self.revision_agent   = RevisionAgent()
        self.action_agent     = ActionAgent()
        self.topology_builder = FireTopologyBuilder()
        self.geometry_proc    = FireGeometryPreprocessor()

    async def _dispatch_tool(
        self, func_name: str, args: dict, context: dict
    ) -> dict | None:

        # ── call_query_agent ──────────────────────────────────────────────────
        if func_name == "call_query_agent":
            query  = args.get("query", context.get("user_request", "소방 설비 설치 기준"))
            result = await self.query_agent.execute(query)
            return {"agent": "query", "result": result}

        # ── call_review_agent ─────────────────────────────────────────────────
        if func_name == "call_review_agent":
            t0 = time.time()
            raw_layout = context.get("raw_layout_data", "{}")

            # 1. 파싱 (구형 execute / 신형 parse 어댑터)
            if hasattr(self.parser_agent, "parse"):
                parsed = self.parser_agent.parse(
                    raw_layout, mapping_table=context.get("mapping_table")
                )
            else:
                parsed = self.parser_agent.execute(raw_layout)
                # 구형 출력 → 표준 elements[] 변환
                raw_ents = parsed.get("parsed_entities", [])
                elements_std = [
                    {
                        "id":       e.get("id", str(i)),
                        "type":     e.get("type", ""),
                        "layer":    e.get("layer", ""),
                        "handle":   e.get("handle", ""),
                        "position": {"x": float(e.get("x", 0)), "y": float(e.get("y", 0))},
                        "bbox":     e.get("bbox"),
                    }
                    for i, e in enumerate(raw_ents)
                ]
                parsed = {"elements": elements_std}

            elements = parsed.get("elements", [])
            t_parse  = time.time() - t0

            # 2. 위상 분석
            topology = self.topology_builder.build(elements)
            parsed["fire_topology"] = topology
            t_topo = time.time() - t0 - t_parse
            logging.info(
                "[FireWorkflow] topology runs=%d heads=%d (%.2fs)",
                topology.get("summary", {}).get("run_count", 0),
                topology.get("summary", {}).get("head_count", 0),
                t_topo,
            )

            # 3. 기하 전처리
            geo = self.geometry_proc.process(elements)
            parsed["head_clearances"]     = geo.get("head_clearances", [])
            parsed["detector_clearances"] = geo.get("detector_clearances", [])
            t_geo = time.time() - t0 - t_parse - t_topo

            # 4. 도메인 추론 RAG
            rag_query  = _build_rag_query(elements)
            rag_results = await self.query_agent.execute(rag_query)
            spec_context = "\n".join(r["content"] for r in rag_results if r.get("content"))
            if not spec_context:
                spec_context = "NFSC 103 스프링클러 헤드 수평거리 2.3m 이하 / NFSC 203 감지기 부착높이 기준"
            t_rag = time.time() - t0 - t_parse - t_topo - t_geo

            target_id = (
                elements[0]["id"] if elements else context.get("current_drawing_id", "UNKNOWN")
            )

            # 5. 규정 검증 — 120초 타임아웃 (구형 check_rules / 신형 check_compliance_parsed 어댑터)
            try:
                if hasattr(self.compliance_agent, "check_compliance_parsed"):
                    violations = await asyncio.wait_for(
                        self.compliance_agent.check_compliance_parsed(target_id, spec_context, parsed),
                        timeout=120.0,
                    )
                else:
                    result_dict = await asyncio.wait_for(
                        self.compliance_agent.check_rules(parsed, spec_context),
                        timeout=120.0,
                    )
                    violations = result_dict.get("violations", [])
            except asyncio.TimeoutError:
                logging.error("[FireWorkflow] compliance 검증 타임아웃(120s) — 빈 violations 반환")
                violations = []
            t_comp = time.time() - t0 - t_parse - t_topo - t_geo - t_rag

            # 6. 리포트 (구형 execute / 신형 generate 어댑터)
            if hasattr(self.report_agent, "generate"):
                report = self.report_agent.generate(violations)
            else:
                report = self.report_agent.execute(violations, [])

            # 7. 수정안 (구형 suggest_fixes / 신형 calculate_fix 어댑터)
            if hasattr(self.revision_agent, "calculate_fix"):
                current_layout = {el["id"]: el.get("position", {}) for el in elements}
                fixes = self.revision_agent.calculate_fix(violations, current_layout)
            else:
                fixes = await self.revision_agent.suggest_fixes(violations)

            t_total = time.time() - t0
            logging.info(
                "[FireTracker] parse=%.2fs topo=%.2fs geo=%.2fs rag=%.2fs comp=%.2fs total=%.2fs",
                t_parse, t_topo, t_geo, t_rag, t_comp, t_total,
            )
            return {
                "agent": "review",
                "result": {"report": report, "fixes": fixes, "rag_references": rag_results},
            }

        # ── call_action_agent ─────────────────────────────────────────────────
        if func_name == "call_action_agent":
            if hasattr(self.action_agent, "analyze_and_fix"):
                result = await self.action_agent.analyze_and_fix(context, domain="fire")
            else:
                result = self.action_agent.execute(args.get("action_data"))
            return {"agent": "action", "result": result}

        return None
