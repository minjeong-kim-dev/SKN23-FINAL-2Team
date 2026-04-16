"""
File    : backend/services/graph/nodes/piping_review_node.py
Author  : 송주엽
Create  : 2026-04-15
Description : 배관 도메인 LangGraph 노드.
              AgentState를 입력받아 매핑 → tool 선택 → 서브 에이전트 실행 후
              review_result / current_step / assistant_response 를 채워 반환합니다.
              메모리 저장은 후속 memory_summary_node 가 자동 처리합니다.

Modification History :
    - 2026-04-15 (송주엽) : LangGraph 아키텍처 전환 — PipingAgent 클래스 → 노드 함수
                            AgentState 기반 입출력, build_memory_prompt_from_state 연동,
                            QueryAgent 결과 → LawReference 변환 추가
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from backend.core.database import SessionLocal
from backend.services import llm_service
from backend.services.agents.piping.schemas import PIPING_SUB_AGENT_TOOLS
from backend.services.agents.piping.sub.mapping import MappingAgent
from backend.services.agents.piping.workflow_handler import PipingWorkflowHandler
from backend.services.graph.prompt_utils import build_memory_prompt_from_state
from backend.services.graph.state import (
    AgentState,
    CurrentStep,
    LawReference,
    PendingFix,
    ReviewResult,
    ViolationItem,
)


# ── LangGraph 노드 진입점 ─────────────────────────────────────────────────────

async def piping_review_node(state: AgentState) -> AgentState:
    """
    배관 도메인 LangGraph 노드.

    [의무 반환 키]
      - review_result    : ReviewResult TypedDict
      - current_step     : "review_completed" | "query_completed" |
                           "pending_fix_review" | "action_ready" | "error"
      - assistant_response: 사용자에게 보여줄 최종 텍스트

    [자동 처리]
      - 메모리(summary_text, recent_chat) 저장은 후속 memory_summary_node 담당
    """
    db = SessionLocal()
    try:
        return await _run_piping(state, db)
    except Exception as exc:
        logging.error("[PipingNode] 처리 중 오류: %s", exc, exc_info=True)
        error_msg = f"배관 에이전트 처리 중 오류가 발생했습니다: {exc}"
        error_result: ReviewResult = {
            "is_violation":   False,
            "violations":     [],
            "suggestions":    [],
            "referenced_laws":[],
            "final_message":  error_msg,
        }
        return {
            **state,
            "review_result":      error_result,
            "current_step":       "error",
            "assistant_response": error_msg,
        }
    finally:
        db.close()


# ── 내부 로직 ────────────────────────────────────────────────────────────────

async def _run_piping(state: AgentState, db) -> AgentState:
    # 1. AgentState에서 필요 데이터 추출
    message         = str(state.get("user_request") or "")
    drawing_data    = state.get("drawing_data") or {}
    pending_fixes_in: list[PendingFix] = list(state.get("pending_fixes") or [])
    session_extra   = state.get("session_extra") or {}
    runtime_meta    = state.get("runtime_meta") or {}

    # org_id / spec_guid : session_extra 또는 runtime_meta 에서 조회
    org_id   = session_extra.get("org_id")   or runtime_meta.get("org_id")
    spec_guid= session_extra.get("spec_guid") or runtime_meta.get("spec_guid")

    current_drawing_id = str(drawing_data.get("drawing_id") or "")
    has_drawing        = bool(drawing_data)

    # drawing_data dict 를 JSON 문자열로 변환 (WorkflowHandler → ParserAgent 에 전달)
    raw_layout = json.dumps(drawing_data, ensure_ascii=False) if has_drawing else "{}"

    # 2. 대화 메모리 (summary_text + recent_chat → 한 덩어리 텍스트)
    memory_text = build_memory_prompt_from_state(state)

    # 3. 내부 컨텍스트 초기화
    context: dict[str, Any] = {
        "org_id":             org_id,
        "spec_guid":          spec_guid,
        "raw_layout_data":    raw_layout,
        "current_drawing_id": current_drawing_id,
        "mapping_table":      None,
        "style_map":          {},
        "entity_type_map":    {},
        "is_mapped":          False,
        "drawing_loaded":     has_drawing,
        "pending_fixes":      pending_fixes_in,
    }

    # 4. 매핑 단계 (도면이 있을 때)
    if has_drawing:
        logging.info("[PipingNode] 1차 규칙 기반 매핑 시작...")
        mapper         = MappingAgent(org_id=org_id, db=db)
        mapping_result = mapper.execute(drawing_data)   # dict 직접 전달 가능

        unmapped = mapping_result.get("unmapped", [])
        if unmapped:
            logging.info("[PipingNode] 2차 LLM 매핑 시작 (%d건)...", len(unmapped))
            llm_mapped = await _llm_map_unmapped(unmapped)
            if llm_mapped:
                mapping_result["term_map"].update(llm_mapped)
                mapping_result["unmapped"] = [k for k in unmapped if k not in llm_mapped]

        context["mapping_table"]   = mapping_result
        context["style_map"]       = mapping_result.get("style_map", {})
        context["entity_type_map"] = mapping_result.get("entity_type_map", {})
        context["is_mapped"]       = True
        logging.info(
            "[PipingNode] 매핑 완료 — term:%d, style:%d, unmapped:%d",
            len(mapping_result.get("term_map", {})),
            len(mapping_result.get("style_map", {})),
            len(mapping_result.get("unmapped", [])),
        )

    # 5. LLM tool 선택 (메모리 포함 시스템 프롬프트)
    system_prompt = _build_system_prompt(context, memory_text)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user",   "content": message},
    ]
    tool_calls = await llm_service.generate_answer(
        messages=messages,
        tools=PIPING_SUB_AGENT_TOOLS,
        tool_choice="auto",
    )

    if not isinstance(tool_calls, list) or not tool_calls:
        logging.warning("[PipingNode] LLM tool 미선택, query fallback 적용")
        tool_calls = [_make_fallback_call(message)]

    logging.info(
        "[PipingNode] 선택된 tool: %s",
        [c["function"]["name"] for c in tool_calls],
    )

    # 6. Tool 실행 (WorkflowHandler)
    workflow        = PipingWorkflowHandler(session=context, db=db)
    workflow_results= await workflow.handle_tool_calls(tool_calls, context)

    # 7. 결과 → AgentState 변환 후 반환
    return _format_state(state, workflow_results)


# ── 시스템 프롬프트 ──────────────────────────────────────────────────────────

def _build_system_prompt(context: dict[str, Any], memory_text: str) -> str:
    """
    현재 도면 상태 + 매핑된 설비 목록 + 수정 대기 항목 + 대화 메모리를 포함한
    배관 에이전트 시스템 프롬프트를 생성합니다.
    """
    drawing_loaded = context.get("drawing_loaded", False)
    is_mapped      = context.get("is_mapped", False)
    pending        = context.get("pending_fixes") or []
    drawing_id     = context.get("current_drawing_id") or ""
    term_map       = (context.get("mapping_table") or {}).get("term_map", {})

    drawing_status = "도면 로드됨" if drawing_loaded else "도면 없음"
    mapping_status = "매핑 완료"   if is_mapped      else "매핑 미완료"
    pending_status = f"수정 대기 {len(pending)}건" if pending else "수정 대기 없음"

    # 설비 목록 요약 (최대 10개) — LLM이 target_id를 올바르게 선택할 수 있도록
    equipment_hint = ""
    if drawing_loaded and term_map:
        sample = list(term_map.items())[:10]
        lines  = "\n".join(f"  - {k}: {v}" for k, v in sample)
        more   = f"\n  ... 외 {len(term_map) - 10}건" if len(term_map) > 10 else ""
        equipment_hint = f"\n\n[도면 설비 목록 (매핑 후, 최대 10건)]\n{lines}{more}"

    # 수정 대기 항목 요약 — LLM이 action tool 필요성 판단
    pending_hint = ""
    if pending:
        lines = "\n".join(
            f"  - {f.get('equipment_id', '?')}: "
            f"{f.get('violation_type', '?')} / {f.get('action', '?')}"
            for f in pending[:5]
        )
        more  = f"\n  ... 외 {len(pending) - 5}건" if len(pending) > 5 else ""
        pending_hint = f"\n\n[수정 대기 항목]\n{lines}{more}"

    drawing_id_hint = f"\n도면 ID: {drawing_id}" if drawing_id else ""

    return (
        f"당신은 20년 경력의 기계설비/배관 전문 엔지니어 AI 에이전트입니다.\n"
        f"현재 상태: {drawing_status} | {mapping_status} | {pending_status}"
        f"{drawing_id_hint}"
        f"{equipment_hint}"
        f"{pending_hint}"
        f"\n\n[대화 메모리]\n{memory_text}"
        f"\n\n[도구 선택 기준]\n"
        f"- call_query_agent  : 시방서·규정·기준 정보 조회 요청\n"
        f"- call_review_agent : 도면 검토 및 위반사항 분석 요청\n"
        f"  ※ target_id는 위 설비 목록의 원본 키(예: GV-50)를 사용하거나, "
        f"전체 검토 시 'ALL' 입력\n"
        f"- call_action_agent : 수정 지시 실행 (수정 대기 항목이 있을 때)\n\n"
        f"반드시 하나의 도구를 선택하세요."
    )


# ── AgentState 변환 ──────────────────────────────────────────────────────────

def _format_state(state: AgentState, workflow_results: list) -> AgentState:
    """
    WorkflowHandler 결과를 AgentState 필수 키로 변환합니다.

    반환 AgentState 변경 키:
      review_result, current_step, assistant_response,
      retrieved_laws, pending_fixes
    """
    violations: list[ViolationItem]   = []
    suggestions: list[str]            = []
    pending_fixes: list[PendingFix]   = []
    referenced_laws: list[str]        = []
    retrieved_laws: list[LawReference]= list(state.get("retrieved_laws") or [])
    final_message                     = ""
    current_step: CurrentStep         = "agent_completed"

    for block in (workflow_results if isinstance(workflow_results, list) else []):
        agent  = block.get("agent")
        result = block.get("result")

        # ── query 결과 ────────────────────────────────────────────────────
        if agent == "query" and isinstance(result, list):
            parts = [r.get("content", "") for r in result[:5] if r.get("content")]
            final_message  = (
                "\n\n---\n\n".join(parts)
                if parts else "관련 시방 조항을 찾지 못했습니다."
            )
            current_step   = "query_completed"
            retrieved_laws = _to_law_references(result)

        # ── review 결과 ───────────────────────────────────────────────────
        elif agent == "review" and isinstance(result, dict):
            report = result.get("report") or {}
            fixes  = result.get("fixes")  or []
            items  = report.get("items")  or []

            violations    = _violations_from_items(items)
            pending_fixes = _build_pending_fixes(fixes, items)
            suggestions   = [f["description"] for f in pending_fixes if f.get("description")]
            referenced_laws = list({
                v.get("legal_reference", "")
                for v in violations if v.get("legal_reference")
            })
            total         = report.get("total_violations", len(violations))
            final_message = (
                f"배관 검토 완료: 위반 {total}건. "
                "수정 항목을 확인하고 적용할 항목을 선택하세요."
            )
            current_step  = "pending_fix_review"

        # ── action 결과 ───────────────────────────────────────────────────
        elif agent == "action":
            final_message = (
                json.dumps(result, ensure_ascii=False)
                if not isinstance(result, str) else result
            )
            current_step = "action_ready"

    if not final_message:
        final_message = "처리가 완료되었습니다."

    review_result: ReviewResult = {
        "is_violation":    len(violations) > 0,
        "violations":      violations,
        "suggestions":     suggestions,
        "referenced_laws": referenced_laws,
        "final_message":   final_message,
    }

    return {
        **state,
        "review_result":      review_result,
        "current_step":       current_step,
        "assistant_response": final_message,   # ← memory_summary_node 가 recent_chat 에 저장
        "retrieved_laws":     retrieved_laws,
        "pending_fixes":      pending_fixes,
    }


# ── 변환 헬퍼 ────────────────────────────────────────────────────────────────

def _to_law_references(query_result: list[dict]) -> list[LawReference]:
    """QueryAgent 반환값 → AgentState LawReference 형식 변환"""
    refs: list[LawReference] = []
    for r in query_result:
        refs.append({
            "chunk_id":       str(r.get("section_id") or r.get("chunk_index") or ""),
            "document_id":    str(r.get("document_id") or ""),
            "legal_reference":str(r.get("section_id") or r.get("doc_name") or ""),
            "snippet":        str(r.get("content") or ""),
            "score":          float(r.get("score") or 0.0),
            "source_type":    str(r.get("source") or "permanent"),
        })
    return refs


def _violations_from_items(items: list) -> list[ViolationItem]:
    """ReportAgent items → AgentState ViolationItem 형식 변환"""
    out: list[ViolationItem] = []
    for item in items:
        req = item.get("required_value")
        out.append({
            "object_id":       str(item.get("equipment_id") or ""),
            "violation_type":  str(item.get("violation_type") or ""),
            "reason":          str(item.get("reason") or ""),
            "legal_reference": str(item.get("reference_rule") or ""),
            "suggestion": (
                f"suggested: {req}" if req else str(item.get("reason") or "")
            ),
            "current_value":  str(item.get("current_value") or ""),
            "required_value": str(item.get("required_value") or ""),
        })
    return out


def _build_pending_fixes(fixes: list, violation_items: list) -> list[PendingFix]:
    """RevisionAgent fixes → AgentState PendingFix 형식 변환 (HITL용)"""
    violation_map = {item.get("equipment_id"): item for item in violation_items}
    result: list[PendingFix] = []
    for fix in fixes:
        eq_id    = fix.get("equipment_id", "")
        proposed = fix.get("proposed_fix") or {}
        action   = proposed.get("action", "")
        violation= violation_map.get(eq_id, {})
        result.append({
            "fix_id":         str(uuid.uuid4()),
            "equipment_id":   eq_id,
            "violation_type": str(violation.get("violation_type", "")),
            "action":         str(action.value if hasattr(action, "value") else action),
            "description":    str(
                violation.get("reason", "") or proposed.get("reason", "")
            ),
            "proposed_fix":   proposed,
        })
    return result


# ── 2차 LLM 매핑 (규칙 기반 미처리 항목) ────────────────────────────────────

async def _llm_map_unmapped(unmapped: list[str]) -> dict[str, str]:
    """
    규칙 기반 1차 매핑에서 처리하지 못한 레이어·블록명을
    LLM이 배관 전문 용어(한국어)로 변환합니다.
    response_format=json_object 으로 마크다운 코드블록 감싸기를 방지합니다.
    """
    if not unmapped:
        return {}

    names_str = "\n".join(f"- {n}" for n in unmapped)
    messages = [
        {
            "role": "system",
            "content": (
                "당신은 배관 도면 전문가입니다.\n"
                "아래 레이어명·블록명 목록을 배관 전문 용어(한국어)로 변환하세요.\n"
                "반드시 JSON 객체 {\"원본명\": \"전문용어\", ...} 형태로만 응답하세요.\n"
                "변환이 불가능한 항목은 포함하지 마세요.\n"
                "예: {\"P-PIPE\": \"배관\", \"E-SYM\": \"전기 심볼\"}"
            ),
        },
        {
            "role": "user",
            "content": f"다음 항목들을 배관 전문 용어로 변환해주세요:\n{names_str}",
        },
    ]
    try:
        result = await llm_service.generate_answer(
            messages=messages,
            response_format={"type": "json_object"},
        )
        if isinstance(result, dict):
            return {k: v for k, v in result.items() if isinstance(v, str)}
        if isinstance(result, str):
            parsed = json.loads(result)
            return {k: v for k, v in parsed.items() if isinstance(v, str)}
    except Exception as exc:
        logging.warning("[PipingNode] 2차 LLM 매핑 실패: %s", exc)
    return {}


def _make_fallback_call(message: str) -> dict:
    """LLM이 tool을 선택하지 않을 경우 query 로 fallback."""
    return {
        "function": {
            "name": "call_query_agent",
            "arguments": json.dumps({"query": message}, ensure_ascii=False),
        }
    }
