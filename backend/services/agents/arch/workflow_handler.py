"""
File    : backend/services/agents/arch/workflow_handler.py
Author  : 김다빈
Create  : 2026-04-15
Modified: 2026-04-24 (Phase 7 — topology/geometry 주입, AsyncSession 전환, BaseWorkflowHandler 상속)
Description : ARCH_SUB_AGENT_TOOLS 기반 툴 호출 처리 및 서브 에이전트 연동

사전 청크 주입:
    document_chunks.category="dictionary" 청크를 spec_context 앞에 합칩니다.
    비표준 레이어/블록명도 ComplianceAgent가 올바르게 해석합니다.
"""

import asyncio
import json
import logging
import re as _re
import time
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from backend.services.agents.common.base_workflow_handler import BaseWorkflowHandler
from backend.services.agents.arch.sub.query import QueryAgent
from backend.services.agents.arch.sub.review.parser import ArchParserAgent
from backend.services.agents.arch.sub.review.compliance import ComplianceAgent
from backend.services.agents.arch.sub.review.report import ReportAgent
from backend.services.agents.arch.sub.review.revision import RevisionAgent
from backend.services.agents.arch.sub.action import ActionAgent
from backend.services.agents.arch.sub.topology import ArchTopologyBuilder
from backend.services.agents.arch.sub.geometry import ArchGeometryPreprocessor
from backend.services import vector_service

# ── 도메인별 RAG 쿼리 ─────────────────────────────────────────────────────────
_DOMAIN_RAG: dict[str, str] = {
    "FIRE_ZONE": "방화구획 면적 기준 건축법 시행령 46조",
    "CORRIDOR":  "복도 유효폭 건축물 피난방화구조 기준",
    "STAIR":     "계단 유효폭 단높이 단너비 기준 건축법",
    "OPENING":   "방화문 개구부 기준 건축법",
}

_FIRE_RE  = _re.compile(r"방화|FIRE.ZONE|방화구획|FP-\d", _re.IGNORECASE)
_CORR_RE  = _re.compile(r"복도|CORR|HALL|CORRIDOR", _re.IGNORECASE)
_STAIR_RE = _re.compile(r"계단|STAIR|STR-", _re.IGNORECASE)
_OPEN_RE  = _re.compile(r"DOOR|WIN|문|창|개구", _re.IGNORECASE)


def _build_rag_query(elements: list[dict]) -> str:
    """레이어·타입 패턴으로 건축 도메인 추론 → RAG 쿼리 반환"""
    layers = " ".join(str(e.get("layer", "")) for e in elements[:80])
    types  = " ".join(str(e.get("type", "")) for e in elements[:80])
    text   = layers + " " + types
    if _FIRE_RE.search(text):
        return _DOMAIN_RAG["FIRE_ZONE"]
    if _CORR_RE.search(text):
        return _DOMAIN_RAG["CORRIDOR"]
    if _STAIR_RE.search(text):
        return _DOMAIN_RAG["STAIR"]
    if _OPEN_RE.search(text):
        return _DOMAIN_RAG["OPENING"]
    return _DOMAIN_RAG["FIRE_ZONE"]  # 기본 건축


class ArchWorkflowHandler(BaseWorkflowHandler):
    def __init__(self, session: Any, db: AsyncSession):
        super().__init__(session, db)
        self.query_agent      = QueryAgent(db)
        self.parser_agent     = ArchParserAgent()
        self.compliance_agent = ComplianceAgent()
        self.report_agent     = ReportAgent()
        self.revision_agent   = RevisionAgent()
        self.action_agent     = ActionAgent()
        self.topology_builder = ArchTopologyBuilder()
        self.geometry_proc    = ArchGeometryPreprocessor()

    async def _dispatch_tool(
        self, func_name: str, args: dict, context: dict
    ) -> dict | None:

        # ── call_query_agent ──────────────────────────────────────────────────
        if func_name == "call_query_agent":
            result = await self.query_agent.execute(
                args.get("query", ""),
                spec_guid=context.get("spec_guid"),
                org_id=context.get("org_id"),
                domain="arch",
            )
            return {"agent": "query", "result": result}

        # ── call_review_agent ─────────────────────────────────────────────────
        if func_name == "call_review_agent":
            t0 = time.time()
            focus_area   = args.get("focus_area", "")
            drawing_data = context.get("drawing_data") or context.get("raw_layout_data") or {}

            # 1. 파싱
            drawing_ctx = self.parser_agent.parse(drawing_data)
            elements    = drawing_ctx.get("elements", [])
            t_parse     = time.time() - t0

            # 2. 위상 분석
            topology = self.topology_builder.build(elements)
            drawing_ctx["arch_topology"] = topology
            t_topo = time.time() - t0 - t_parse
            logging.info(
                "[ArchWorkflow] topology spaces=%d fire_zones=%d (%.2fs)",
                topology.get("summary", {}).get("space_count", 0),
                topology.get("summary", {}).get("fire_zone_count", 0),
                t_topo,
            )

            # 3. 기하 전처리
            geo = self.geometry_proc.process(elements)
            drawing_ctx["wall_clearances"]   = geo.get("wall_clearances", [])
            drawing_ctx["opening_analysis"]  = geo.get("opening_analysis", [])
            drawing_ctx["corridor_widths"]   = geo.get("corridor_widths", [])
            t_geo = time.time() - t0 - t_parse - t_topo

            # 4. 도메인 추론 RAG
            rag_query = (
                f"건축법 {focus_area} 기준" if focus_area
                else _build_rag_query(elements)
            )
            rag_results = await self.query_agent.execute(
                rag_query,
                spec_guid=context.get("spec_guid"),
                org_id=context.get("org_id"),
                domain="arch",
                limit=5,
            )
            spec_context = "\n\n".join(r["content"] for r in rag_results if r.get("content"))
            t_rag = time.time() - t0 - t_parse - t_topo - t_geo

            # 사전 청크 주입 (category="dictionary")
            try:
                dict_chunks = await vector_service.get_dictionary_chunks(self.db, domain="건축")
                if dict_chunks:
                    dict_context = "\n\n".join(c.content for c in dict_chunks)
                    spec_context = (
                        "[레이어/블록명 사전]\n" + dict_context
                        + "\n\n---\n\n[건축법 법규]\n" + spec_context
                    )
                    logging.info("[ArchWorkflow] 사전 청크 %d개 주입", len(dict_chunks))
            except Exception as e:
                logging.warning("[ArchWorkflow] 사전 청크 조회 실패 (계속): %s", e)

            if not spec_context:
                logging.warning("[ArchWorkflow] RAG 결과 없음 — compliance 건너뜀")

            # 5. 규정 검증 — 120초 타임아웃
            try:
                violations = (
                    await asyncio.wait_for(
                        self.compliance_agent.check_compliance(drawing_ctx, spec_context, focus_area),
                        timeout=120.0,
                    )
                    if spec_context else []
                )
            except asyncio.TimeoutError:
                logging.error("[ArchWorkflow] compliance 검증 타임아웃(120s) — 빈 violations 반환")
                violations = []
            t_comp = time.time() - t0 - t_parse - t_topo - t_geo - t_rag

            # 6. 리포트
            report = self.report_agent.generate(violations, focus_area=focus_area)

            # 7. 수정안
            fixes = self.revision_agent.calculate_fix(violations)

            t_total = time.time() - t0
            logging.info(
                "[ArchTracker] parse=%.2fs topo=%.2fs geo=%.2fs rag=%.2fs comp=%.2fs total=%.2fs",
                t_parse, t_topo, t_geo, t_rag, t_comp, t_total,
            )
            return {
                "agent": "review",
                "result": {"report": report, "fixes": fixes, "rag_references": rag_results},
            }

        # ── call_action_agent ─────────────────────────────────────────────────
        if func_name == "call_action_agent":
            raw = args.get("modifications")
            modifications = []
            if raw:
                try:
                    modifications = json.loads(raw) if isinstance(raw, str) else raw
                except Exception:
                    pass
            else:
                modifications = list(context.get("pending_fixes") or [])
            result = self.action_agent.generate_command(modifications)
            return {"agent": "action", "result": result}

        return None
