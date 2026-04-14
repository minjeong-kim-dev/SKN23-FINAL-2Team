"""
File    : backend/services/agents/piping/piping_agent.py
Author  : 송주엽
Create  : 2026-04-07
Description : 배관 도메인 agent

Modification History :
    - 2026-04-07 (이지우) : 초기 구조 생성
    - 2026-04-08 (양지일) : 클래스명 및 공통 실행 인터페이스 정리
    - 2026-04-08 (송주엽) : 배관 도메인 agent 세부 로직 초안 작성
    - 2026-04-14 (송주엽) : OpenAI 클라이언트 제거, llm_service.generate_answer() 사용
    - 2026-04-14 (송주엽) : 무인수 생성자, run(payload, db)로 AgentService 연동, org_id 매핑·컨텍스트 정규화
    - 2026-04-14 (송주엽) : classify_intent 제거, LLM tool calling 방식으로 전환
"""

import json
import logging
import uuid
from typing import Any, Dict

from sqlalchemy.orm import Session

from backend.core.database import SessionLocal
from backend.services.agents.base import BaseAgent
from backend.services.agents.piping.schemas import PIPING_SUB_AGENT_TOOLS
from backend.services.agents.piping.sub.mapping import MappingAgent
from backend.services.agents.piping.workflow_handler import PipingWorkflowHandler
from backend.services import llm_service


def _build_piping_context(payload: dict[str, Any]) -> dict[str, Any]:
    drawing_data = payload.get("drawing_data") or {}
    raw = payload.get("raw_layout_data")
    if raw is None:
        raw = json.dumps(drawing_data, ensure_ascii=False) if drawing_data else "{}"
    elif isinstance(raw, dict):
        raw = json.dumps(raw, ensure_ascii=False)
    elif not isinstance(raw, str):
        raw = "{}"

    has_drawing = bool(drawing_data) or (raw and raw != "{}")

    return {
        "org_id": payload.get("org_id"),
        "spec_guid": payload.get("spec_guid"),
        "raw_layout_data": raw,
        "current_drawing_id": str(
            payload.get("current_drawing_id")
            or drawing_data.get("drawing_id")
            or ""
        ),
        "mapping_table": payload.get("mapping_table"),
        "is_mapped": bool(payload.get("is_mapped", False) or payload.get("mapping_table")),
        "drawing_loaded": bool(payload.get("drawing_loaded", has_drawing)),
        "pending_fixes": list(payload.get("pending_fixes") or []),
    }


def _build_system_prompt(context: dict[str, Any]) -> str:
    drawing_status = "도면 로드됨" if context.get("drawing_loaded") else "도면 없음"
    mapping_status = "매핑 완료" if context.get("is_mapped") else "매핑 미완료"
    pending = context.get("pending_fixes") or []
    pending_status = f"수정 대기 {len(pending)}건" if pending else "수정 대기 없음"

    return f"""당신은 20년 경력의 기계설비/배관 전문 엔지니어 AI 에이전트입니다.
현재 상태: {drawing_status} | {mapping_status} | {pending_status}

[도구 선택 기준]
- call_query_agent  : 시방서·규정·기준 정보 조회 요청
- call_review_agent : 도면 검토 및 위반사항 분석 요청 (도면이 로드되어 있어야 함)
- call_action_agent : 수정 지시 실행 (pending_fixes 목록이 있어야 함)

반드시 하나의 도구를 선택하세요."""


def _make_fallback_call(message: str) -> dict:
    """LLM이 tool을 선택하지 않을 경우 query 로 fallback."""
    return {
        "function": {
            "name": "call_query_agent",
            "arguments": json.dumps({"query": message}, ensure_ascii=False),
        }
    }


class PipingAgent(BaseAgent):
    domain = "pipe"
    review_label = "배관 도면 검토"

    def __init__(self):
        super().__init__()

    async def run(self, payload: dict[str, Any], db: Session | None = None) -> dict[str, Any]:
        own_db = False
        if db is None:
            db = SessionLocal()
            own_db = True
        try:
            return await self._run_workflow(payload, db)
        finally:
            if own_db and db is not None:
                db.close()

    async def _run_workflow(self, payload: dict[str, Any], db: Session) -> dict[str, Any]:
        message = str(payload.get("message") or payload.get("user_request") or "")
        context = _build_piping_context(payload)

        # 1. 도면 로드 시 매핑 먼저 처리 (LLM 호출 전)
        if context.get("drawing_loaded") and not context.get("is_mapped", False):
            logging.info("[PipingAgent] 매핑 시작...")
            org_id = context.get("org_id")
            mapping_result = MappingAgent(org_id=org_id, db=db).execute(
                context.get("raw_layout_data", "{}")
            )
            context["mapping_table"] = mapping_result
            context["is_mapped"] = True

        # 2. LLM이 PIPING_SUB_AGENT_TOOLS 중 하나를 선택
        messages = [
            {"role": "system", "content": _build_system_prompt(context)},
            {"role": "user", "content": message},
        ]
        tool_calls = await llm_service.generate_answer(
            messages=messages,
            tools=PIPING_SUB_AGENT_TOOLS,
            tool_choice="auto",
        )

        if not isinstance(tool_calls, list) or not tool_calls:
            logging.warning("[PipingAgent] LLM tool 미선택, query fallback 적용")
            tool_calls = [_make_fallback_call(message)]

        logging.info(
            "[PipingAgent] 선택된 tool: %s",
            [c["function"]["name"] for c in tool_calls],
        )

        # 3. 선택된 tool(s) 실행
        workflow = PipingWorkflowHandler(session=context, db=db)
        workflow_results = await workflow.handle_tool_calls(tool_calls, context)
        return self._format_agent_response(payload, workflow_results)

    async def handle_message(
        self,
        message: str,
        context: Dict[str, Any] | None = None,
        db: Session | None = None,
    ):
        """사용자 메시지 처리 진입점 (테스트·직접 호출용)"""
        merged = dict(context or {})
        merged["message"] = message
        return await self.run(merged, db=db)

    def _format_agent_response(
        self,
        payload: dict[str, Any],
        workflow_results: Any,
    ) -> dict[str, Any]:
        drawing_data = payload.get("drawing_data") or {}
        retrieved_laws = payload.get("retrieved_laws") or []
        active_object_ids = list(payload.get("active_object_ids") or [])

        if isinstance(workflow_results, dict) and workflow_results.get("error"):
            return {
                "domain": self.domain,
                "current_step": "error",
                "drawing_data": drawing_data,
                "retrieved_laws": retrieved_laws,
                "review_result": {
                    "is_violation": False,
                    "violations": [],
                    "suggestions": [],
                    "referenced_laws": [],
                    "final_message": str(workflow_results.get("error", "Unknown error")),
                },
                "active_object_ids": active_object_ids,
                "received_payload": payload,
            }

        violations: list[dict[str, str]] = []
        suggestions: list[str] = []
        pending_fixes: list[dict] = []
        final_message = ""
        current_step = "agent_completed"
        referenced_laws: list[str] = []

        blocks = workflow_results if isinstance(workflow_results, list) else []

        for block in blocks:
            agent = block.get("agent")
            result = block.get("result")
            if agent == "query" and isinstance(result, list):
                parts = [r.get("content", "") for r in result[:5] if r.get("content")]
                final_message = (
                    "\n\n---\n\n".join(parts)
                    if parts
                    else "관련 시방 조항을 찾지 못했습니다."
                )
                current_step = "query_completed"
            elif agent == "review" and isinstance(result, dict):
                report = result.get("report") or {}
                fixes = result.get("fixes") or []
                violations = self._violations_from_report_items(report.get("items") or [])
                pending_fixes = self._build_pending_fixes(fixes, report.get("items") or [])
                suggestions = [f["description"] for f in pending_fixes if f.get("description")]
                referenced_laws = list(
                    {
                        v.get("legal_reference", "")
                        for v in violations
                        if v.get("legal_reference")
                    }
                )
                total = report.get("total_violations", len(violations))
                final_message = (
                    f"배관 검토 완료: 위반 {total}건. 수정 항목을 확인하고 적용할 항목을 선택하세요."
                )
                current_step = "pending_fix_review"
            elif agent == "action":
                final_message = (
                    json.dumps(result, ensure_ascii=False)
                    if not isinstance(result, str)
                    else result
                )
                current_step = "action_ready"

        if not final_message:
            final_message = "처리가 완료되었습니다."

        return {
            "domain": self.domain,
            "current_step": current_step,
            "drawing_data": drawing_data,
            "retrieved_laws": retrieved_laws,
            "review_result": {
                "is_violation": len(violations) > 0,
                "violations": violations,
                "suggestions": suggestions,
                "referenced_laws": referenced_laws,
                "final_message": final_message,
            },
            "pending_fixes": pending_fixes,
            "active_object_ids": active_object_ids,
            "received_payload": payload,
        }

    @staticmethod
    def _build_pending_fixes(fixes: list, violation_items: list) -> list[dict]:
        """RevisionAgent fixes를 HITL용 PendingFix 목록으로 변환합니다."""
        violation_map = {item.get("equipment_id"): item for item in violation_items}
        result = []
        for fix in fixes:
            eq_id = fix.get("equipment_id", "")
            proposed = fix.get("proposed_fix") or {}
            action = proposed.get("action", "")
            violation = violation_map.get(eq_id, {})
            result.append({
                "fix_id": str(uuid.uuid4()),
                "equipment_id": eq_id,
                "violation_type": str(violation.get("violation_type", "")),
                "action": str(action.value if hasattr(action, "value") else action),
                "description": str(
                    violation.get("reason", "") or proposed.get("reason", "")
                ),
                "proposed_fix": proposed,
            })
        return result

    @staticmethod
    def _violations_from_report_items(items: list) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        for item in items:
            req = item.get("required_value")
            out.append(
                {
                    "object_id": str(item.get("equipment_id") or ""),
                    "violation_type": str(item.get("violation_type") or ""),
                    "reason": str(item.get("reason") or ""),
                    "legal_reference": str(item.get("reference_rule") or ""),
                    "suggestion": (
                        f"suggested: {req}" if req else str(item.get("reason") or "")
                    ),
                    "current_value": str(item.get("current_value") or ""),
                    "required_value": str(item.get("required_value") or ""),
                }
            )
        return out
