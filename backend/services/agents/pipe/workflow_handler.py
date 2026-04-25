"""
File    : backend/services/agents/piping/workflow_handler.py
Author  : 송주엽
Create  : 2026-04-09
Description : PIPE_SUB_AGENT_TOOLS 스키마 기반 툴 호출 처리 및 서브 에이전트 연동

Modification History :
    - 2026-04-09 (송주엽) : 서브 에이전트 연동 워크플로우 통제 로직 초기 작성
    - 2026-04-14 (송주엽) : 생성자 인자 통일(session, db) 및 async 처리,
                            QueryAgent/ComplianceAgent를 vector_service/llm_service 기반으로 수정
    - 2026-04-15 (송주엽) : layout_data를 context.raw_layout_data로 fallback,
                            target_id="ALL" 처리, parser 출력에서 current_layout 올바르게 추출
    - 2026-04-19 (김지우) : get_cad_entity_info 툴 호출 및 결과 처리 로직 구현
    - 2026-04-22 : call_review — ComplianceAgent.check_compliance_parsed (elements 다회 LLM)
"""

import asyncio
import json
import logging
import re as _re
from typing import Dict, Any

from sqlalchemy.ext.asyncio import AsyncSession
# from sqlalchemy.orm import Session (제거)

from backend.services.agents.pipe.sub.query import QueryAgent
from backend.services.agents.pipe.sub.review.parser import ParserAgent
from backend.services.agents.pipe.sub.review.compliance import ComplianceAgent
from backend.services.agents.pipe.sub.review.report import ReportAgent
from backend.services.agents.pipe.sub.review.revision import RevisionAgent
from backend.services.agents.pipe.sub.action import ActionAgent
from backend.services.agents.pipe.sub.topology import PipeTopologyBuilder
from backend.services.agents.pipe.sub.geometry import GeometryPreprocessor


_GAS_LAYER_RE = _re.compile(r"GAS|가스|L4", _re.IGNORECASE)


def _enrich_with_object_mapping(elements: list[dict], obj_mapping: list[dict]) -> None:
    """object_mapping label(텍스트 주석)로 elements의 diameter_mm·material을 보강.

    object_mapping 구조: [{"block_handle": str, "label": str, ...}, ...]
    - 숫자 label (예: "20") → diameter_mm = 20.0
    - "G" 접두어 또는 가스 레이어 → material = "GAS"
    """
    if not obj_mapping:
        return
    handle_map: dict[str, dict] = {
        m["block_handle"]: m for m in obj_mapping if m.get("block_handle")
    }
    for el in elements:
        layer = str(el.get("layer") or "")
        if el.get("material") == "UNKNOWN" and _GAS_LAYER_RE.search(layer):
            el["material"] = "GAS"

        m = handle_map.get(str(el.get("handle") or ""))
        if not m:
            continue
        label = str(m.get("label") or "")
        if el.get("diameter_mm", 0) == 0:
            nm = _re.search(r"(\d+(?:\.\d+)?)", label)
            if nm:
                el["diameter_mm"] = float(nm.group(1))
        if el.get("material") == "UNKNOWN" and _re.match(r"^G", label, _re.IGNORECASE):
            el["material"] = "GAS"


_DOMAIN_RAG: dict[str, str] = {
    "GAS":   "가스 배관 안전규정 KGS 가스누설차단기 밸브 이격거리 설치위치 기준",
    "WATER": "급수 급탕 배관 이격거리 직경 재질 기준 규정",
    "FIRE":  "소화 스프링클러 배관 이격거리 헤드 간격 기준 규정",
    "HVAC":  "냉난방 공조 덕트 배관 이격거리 설치 기준 규정",
}
_DOMAIN_LAYER_RE = _re.compile(
    r"GAS|가스|L4|FIRE|소화|SPRINK|CWS|HWS|급수|급탕|HVAC|냉난방", _re.IGNORECASE
)


def _build_rag_query(elements: list[dict]) -> str:
    """elements의 material·layer에서 도메인을 추론하여 특화 RAG 쿼리를 생성한다."""
    materials = {str(e.get("material") or "").upper() for e in elements}
    layers    = {str(e.get("layer") or "") for e in elements}

    for domain, query in _DOMAIN_RAG.items():
        if domain in materials:
            return query
    # 레이어명으로 폴백
    for layer in layers:
        m = _DOMAIN_LAYER_RE.search(layer)
        if m:
            kw = m.group(0).upper()
            for domain, query in _DOMAIN_RAG.items():
                if kw in query.upper() or kw in domain:
                    return query
    # 일반 배관
    type_set = list({e.get("type", "") for e in elements if e.get("type")})[:4]
    return f"배관 설비 이격거리 설치위치 직경 기준 규정: {', '.join(type_set)}"


class PipeWorkflowHandler:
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
                    domain="pipe",
                )
                logging.info(
                    "[PipingDebug] call_query_agent chunks=%s",
                    len(result) if isinstance(result, list) else 0,
                )
                final_actions.append({"agent": "query", "result": result})

            # ── call_review_agent ─────────────────────────────────────────
            elif func_name == "call_review_agent":
                target_id = args.get("target_id", "ALL")
                import time
                t_start = time.time()

                # layout_data: LLM 인자 → context fallback (LLM은 spec_context·layout_data를 제공하지 않아도 됨)
                raw_layout = context.get("raw_layout_data", "{}")

                # 1. 도면 파싱 (C# 엔티티 형식 → 정규화)
                t0 = time.time()
                parsed = self.parser_agent.parse(
                    raw_layout,
                    mapping_table=context.get("mapping_table"),
                )
                elements = parsed.get("elements", [])
                _enrich_with_object_mapping(elements, context.get("object_mapping") or [])
                t_parser = time.time() - t0

                if not elements:
                    logging.warning(
                        "[WorkflowHandler] 파싱된 요소 없음 — "
                        "drawing_data에 'entities' 키가 있는지 확인하세요."
                    )

                # 1b. 배관 토폴로지 — LINE 끝점 근접으로 pipe_run 구성
                t0 = time.time()
                topology = PipeTopologyBuilder().build(elements)
                parsed["pipe_topology"] = topology
                t_topology = time.time() - t0
                logging.info(
                    "[WorkflowHandler] topology runs=%d unconnected=%d blocks=%d (%.2fs)",
                    topology["summary"]["run_count"],
                    topology["summary"]["unconnected_lines"],
                    topology["summary"]["block_count"],
                    t_topology,
                )

                # 1c. 기하 전처리 — MEP-MEP 이격, proxy_wall 추출
                t0 = time.time()
                geo = GeometryPreprocessor().process(elements)
                parsed["mep_clearances"]  = geo["mep_clearances"]
                parsed["wall_clearances"] = geo["wall_clearances"]
                # arch_elements 없을 때 proxy_walls로 보완
                if not parsed.get("arch_elements") and geo["proxy_walls"]:
                    parsed["arch_elements"] = geo["proxy_walls"]
                    logging.info(
                        "[WorkflowHandler] arch_elements 없음 → proxy_walls %d개 주입",
                        len(geo["proxy_walls"]),
                    )
                t_geo = time.time() - t0
                logging.info(
                    "[WorkflowHandler] geometry proxy_walls=%d mep_pairs=%d wall_pairs=%d (%.2fs)",
                    geo["summary"]["proxy_walls"],
                    len(geo["mep_clearances"]),
                    len(geo["wall_clearances"]),
                    t_geo,
                )

                # 2. target_id 결정
                effective_target = target_id
                # 3. 시방서 RAG 검색 — 도메인 추론 기반 특화 쿼리
                t0 = time.time()
                rag_query = _build_rag_query(elements)

                logging.info("[WorkflowHandler] RAG query (domain): %s", rag_query)
                rag_results = await self.query_agent.execute(
                    rag_query,
                    spec_guid=context.get("spec_guid"),
                    org_id=context.get("org_id"),
                    domain="pipe",
                    limit=5,
                )
                spec_context = "\n".join(
                    r["content"] for r in rag_results if r.get("content")
                )
                t_query = time.time() - t0

                if not spec_context:
                    logging.warning(
                        "[WorkflowHandler] spec_context RAG 결과 없음 "
                        "(target_id=%s). compliance 검증을 건너뜁니다.",
                        effective_target,
                    )

                # 4. 규정 검증 (spec_context 없으면 건너뜀) — 120초 타임아웃 적용
                t0 = time.time()
                try:
                    violations = (
                        await asyncio.wait_for(
                            self.compliance_agent.check_compliance_parsed(
                                effective_target, spec_context, parsed
                            ),
                            timeout=120.0,
                        )
                        if spec_context
                        else []
                    )
                except asyncio.TimeoutError:
                    logging.error(
                        "[WorkflowHandler] compliance 검증 타임아웃(120s) target=%s — 빈 violations 반환",
                        effective_target,
                    )
                    violations = []
                t_compliance = time.time() - t0

                # 5. 리포트 생성
                t0 = time.time()
                report = self.report_agent.generate(
                    violations, drawing_id=context.get("current_drawing_id", "")
                )
                t_report = time.time() - t0

                # 6. 수정 대안 계산
                t0 = time.time()
                current_layout = {
                    el["id"]: el.get("position", {})
                    for el in elements
                }
                fixes = self.revision_agent.calculate_fix(violations, current_layout)
                t_revision = time.time() - t0

                t_total = time.time() - t_start
                logging.info(
                    "[PipingTracker] Parser=%.2fs Topology=%.2fs Geo=%.2fs RAG=%.2fs Compliance=%.2fs Report=%.2fs Revision=%.2fs | Total=%.2fs",
                    t_parser, t_topology, t_geo, t_query, t_compliance, t_report, t_revision, t_total,
                )

                logging.info(
                    "[PipingDebug] call_review_agent report_items=%s fixes=%s",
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
            # 결과 fixes[].handle + auto_fix → state.pending_fixes → (별도) REVIEW_RESULT UI/C# RevCloud, 적용은 APPROVE_FIX
            elif func_name == "call_action_agent":
                result = await self.action_agent.analyze_and_fix(context, domain="pipe")
                fixes = (result or {}).get("fixes") or []
                logging.info(
                    "[PipingDebug] call_action_agent fixes=%d sample_handles=%s",
                    len(fixes),
                    [f.get("handle") for f in fixes[:5]],
                )
                final_actions.append({"agent": "action", "result": result})

            # ── get_cad_entity_info ───────────────────────────────────────
            elif func_name == "get_cad_entity_info":
                from backend.services.agents.common.tools.common_tools import get_cad_entity_info_tool
                import json as _json
                handle = args.get("handle", "")
                # 건축/배관 분리 후 raw_layout은 mep subset일 수 있음 — 핸들 조회는 전체 drawing_data 우선
                full_dd = context.get("drawing_data")
                if isinstance(full_dd, dict) and (full_dd.get("entities") or full_dd.get("elements")):
                    drawing_data_str = _json.dumps(
                        {"entities": full_dd.get("entities") or full_dd.get("elements") or []},
                        ensure_ascii=False,
                    )
                else:
                    raw_layout = context.get("raw_layout_data", "{}")
                    if isinstance(raw_layout, dict):
                        drawing_data_str = _json.dumps(raw_layout, ensure_ascii=False)
                    else:
                        drawing_data_str = raw_layout or "{}"
                # get_cad_entity_info_tool 은 LangChain @tool 이므로 .invoke 로 호출
                result_str = get_cad_entity_info_tool.invoke({"handle": handle, "drawing_data": drawing_data_str})
                final_actions.append({"agent": "cad_info", "result": result_str})

        return final_actions
