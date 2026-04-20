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
    - 2026-04-19 (김지우) : cad_info 툴 실행 결과 데이터 포맷팅 보강
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from backend.core.database import SessionLocal
from backend.services import llm_service
from backend.services.agents.common.multi_object_mapper import (
    LayerBonusConfig,
    find_best_match,
    llm_fallback_resolver,
)
from backend.services.agents.common.tools.piping_tools import PIPING_SUB_AGENT_TOOLS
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

# 배관 도메인 레이어 보너스 설정 (L4=배관 블록, TEX=배관 주석 텍스트)
_PIPING_LAYER_BONUS = LayerBonusConfig(block_layer="L4", text_layer="TEX", bonus=20.0)

# 다중객체 매핑 파라미터
_MAPPING_MAX_DIST_MM    = 10_000.0  # 도면 스케일 고려 (mm)
_MAPPING_AMBIG_THRESHOLD = 30.0     # 강화된 스코어링에 맞춰 조정 (기존 10 → 30)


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
    async with SessionLocal() as db:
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


# ── 내부 로직 ────────────────────────────────────────────────────────────────

async def _run_piping(state: AgentState, db: AsyncSession) -> AgentState:
    import time as _time
    t0 = _time.time()
    def _lap(label: str, since: float) -> float:
        now = _time.time()
        print(f"[PipingNode TRACK]  {label:<30} {now - since:5.1f}s  (누적 {now - t0:5.1f}s)")
        return now

    # 1. AgentState에서 필요 데이터 추출
    message         = str(state.get("user_request") or "")
    drawing_data    = state.get("drawing_data") or {}
    pending_fixes_in: list[PendingFix] = list(state.get("pending_fixes") or [])
    session_extra   = state.get("session_extra") or {}
    runtime_meta    = state.get("runtime_meta") or {}

    org_id   = session_extra.get("org_id")   or runtime_meta.get("org_id")
    spec_guid= session_extra.get("spec_guid") or runtime_meta.get("spec_guid")

    current_drawing_id = str(drawing_data.get("drawing_id") or "")
    has_drawing        = bool(drawing_data)

    raw_layout = json.dumps(drawing_data, ensure_ascii=False) if has_drawing else "{}"

    # 2. 대화 메모리
    memory_text = build_memory_prompt_from_state(state)

    # 3. 내부 컨텍스트 초기화
    context: dict[str, Any] = {
        "org_id":             org_id,
        "spec_guid":          spec_guid,
        "raw_layout_data":    raw_layout,
        "drawing_data":       drawing_data,
        "active_object_ids":  list(state.get("active_object_ids") or []),
        "retrieved_laws":     list(state.get("retrieved_laws") or []),
        "current_drawing_id": current_drawing_id,
        "mapping_table":      None,
        "style_map":          {},
        "entity_type_map":    {},
        "is_mapped":          False,
        "drawing_loaded":     has_drawing,
        "pending_fixes":      pending_fixes_in,
    }

    lap_t = _lap("1~3. 초기화", t0)

    # 4a. 이름 기반 매핑 (레이어·블록명 → 배관 전문 용어)
    if has_drawing:
        mapper = MappingAgent(org_id=org_id, db=db)

        # DB 룰 로드 상태 디버그
        db_rule_count = len(mapper._db_rules)
        prefix_count = len(mapper._prefix_map)
        exact_count = len(mapper._exact_map)
        etype_count = len(mapper._entity_type_map)
        print(f"[PipingNode MAP]  DB 매핑 룰: org_id={org_id}, "
              f"총={db_rule_count}건 (PREFIX={prefix_count}, EXACT/LAYER/BLOCK={exact_count}, ENTITY_TYPE={etype_count})")
        if db_rule_count == 0:
            print(f"[PipingNode MAP]  ⚠ DB 룰 없음 → 내장 기본 사전({len(mapper.term_map)}개)만 사용")
        else:
            for rule in mapper._db_rules[:5]:
                print(f"[PipingNode MAP]    DB룰: {rule.source_key} → {rule.standard_name} ({rule.rule_type})")

        mapping_result = mapper.execute(drawing_data)
        lap_t = _lap("4a. 규칙 기반 이름 매핑", lap_t)

        unmapped = mapping_result.get("unmapped", [])
        if unmapped:
            print(f"[PipingNode TRACK]  4a-LLM 2차 매핑 대상: {len(unmapped)}건")
            llm_mapped = await _llm_map_unmapped(unmapped)
            if llm_mapped:
                mapping_result["term_map"].update(llm_mapped)
                mapping_result["unmapped"] = [k for k in unmapped if k not in llm_mapped]
            lap_t = _lap("4a-LLM. 2차 이름 매핑", lap_t)

        context["mapping_table"]   = mapping_result
        context["style_map"]       = mapping_result.get("style_map", {})
        context["entity_type_map"] = mapping_result.get("entity_type_map", {})
        context["is_mapped"]       = True

        term_map = mapping_result.get("term_map", {})
        unmapped_final = mapping_result.get("unmapped", [])
        print(f"[PipingNode MAP]  이름 매핑 결과: 성공={len(term_map)}건, 실패={len(unmapped_final)}건")
        if term_map:
            for k, v in list(term_map.items())[:5]:
                print(f"[PipingNode MAP]    ✓ {k} → {v}")
        if unmapped_final:
            print(f"[PipingNode MAP]    ✗ 미매핑: {unmapped_final[:10]}")

        # 4b. 다중 객체 위치 매핑 (TEXT↔BLOCK 공간 매핑)
        raw_entities = drawing_data.get("entities") or drawing_data.get("elements") or []
        text_count = sum(1 for e in raw_entities if e.get("type") in ("TEXT", "MTEXT"))
        block_count = sum(1 for e in raw_entities if e.get("type") == "BLOCK")
        print(f"[PipingNode MAP]  도면 엔티티: 전체={len(raw_entities)}, TEXT/MTEXT={text_count}, BLOCK={block_count}")

        session_id = (state.get("session_meta") or {}).get("session_id") or str(state.get("session_id") or "")
        context["object_mapping"] = await _run_object_mapping(
            drawing_data, session_id, db
        )
        lap_t = _lap("4b. 다중객체 위치 매핑", lap_t)

        obj_mappings = context["object_mapping"]
        auto_cnt = sum(1 for m in obj_mappings if m.get("method") == "auto")
        llm_cnt = sum(1 for m in obj_mappings if m.get("method") == "llm_fallback")
        print(f"[PipingNode MAP]  객체 매핑 결과: 총={len(obj_mappings)}쌍 (자동={auto_cnt}, LLM={llm_cnt})")
        for pair in obj_mappings[:3]:
            print(f"[PipingNode MAP]    {pair.get('label','?')}: text={pair.get('text_handle')} → block={pair.get('block_handle')} ({pair.get('method')}, score={pair.get('score',0):.1f})")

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
    lap_t = _lap("5. LLM 도구 선택", lap_t)

    # LLM이 도구 없이 텍스트로 직접 응답한 경우 → 그대로 반환 (일반 대화)
    if isinstance(tool_calls, str) and tool_calls.strip():
        logging.info("[PipingNode] LLM 텍스트 직접 응답 — 도구 호출 없음")
        return _format_state(state, [{"agent": "direct", "result": tool_calls.strip()}])

    if not isinstance(tool_calls, list) or not tool_calls:
        logging.warning("[PipingNode] LLM tool 미선택, fallback 적용 (drawing=%s)", has_drawing)
        tool_calls = [_make_fallback_call(message, has_drawing)]

    tool_names = [c["function"]["name"] for c in tool_calls]
    print(f"[PipingNode TRACK]  선택된 tool: {tool_names}")

    # 6. Tool 실행 (WorkflowHandler)
    workflow        = PipingWorkflowHandler(session=context, db=db)
    workflow_results= await workflow.handle_tool_calls(tool_calls, context)
    lap_t = _lap(f"6. Tool 실행 ({','.join(tool_names)})", lap_t)

    # 7. 결과 → AgentState 변환 후 반환
    result = _format_state(state, workflow_results)
    print(f"[PipingNode TRACK] ■ piping_review_node 총 {_time.time() - t0:.1f}s")
    return result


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

        # ── action 결과 (LLM 선택 객체 분석) ────────────────────────────────
        elif agent == "action" and isinstance(result, dict):
            action_fixes  = result.get("fixes") or []
            violations    = _violations_from_action_fixes(action_fixes)
            pending_fixes = _pending_from_action_fixes(action_fixes)
            suggestions   = [f["description"] for f in pending_fixes if f.get("description")]
            referenced_laws = []
            final_message = result.get("message", "선택 객체 수정 분석이 완료되었습니다.")
            current_step  = "pending_fix_review"
            
        # ── cad_info 결과 ─────────────────────────────────────────────────
        elif agent == "cad_info":
            final_message = f"CAD 객체 정보 조회 결과:\n{result}"
            current_step = "agent_completed"

        # ── 직접 텍스트 응답 (일반 대화) ──────────────────────────────────
        elif agent == "direct" and isinstance(result, str):
            final_message = result
            current_step = "agent_completed"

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


def _make_fallback_call(message: str, has_drawing: bool = False) -> dict:
    """LLM이 tool을 선택하지 않을 경우 fallback.
    도면이 로드된 상태면 call_review_agent(ALL), 없으면 call_query_agent.
    """
    if has_drawing:
        return {
            "function": {
                "name": "call_review_agent",
                "arguments": json.dumps({"target_id": "ALL"}, ensure_ascii=False),
            }
        }
    return {
        "function": {
            "name": "call_query_agent",
            "arguments": json.dumps(
                {"query": message or "배관 규정 검토"}, ensure_ascii=False
            ),
        }
    }


# ── 4b. 다중 객체 위치 매핑 ───────────────────────────────────────────────────

async def _run_object_mapping(
    drawing_data: dict,
    session_id: str,
    db,
) -> list[dict]:
    """
    도면 내 TEXT/MTEXT 엔티티와 BLOCK 엔티티를 공간적으로 매핑합니다.

    1차: 거리·회전각·레이어 가중치 점수 → 자동 확정
    2차: 모호 케이스(점수 차 ≤ 10) → sLLM 최종 판단

    결과를 cad_entities.properties 에 저장하고
    매핑 목록 [{"text_handle", "block_handle", "label", "score", "method"}, ...] 를 반환합니다.
    """
    from backend.services.agents.piping.sub.mapping import _is_ignored_layer

    raw_entities: list = (
        drawing_data.get("entities") or drawing_data.get("elements") or []
    )
    text_entities = [
        e for e in raw_entities
        if e.get("type") in ("TEXT", "MTEXT")
        and not _is_ignored_layer(str(e.get("layer", "")))
    ]
    block_entities = [
        e for e in raw_entities
        if e.get("type") == "BLOCK"
        and not _is_ignored_layer(str(e.get("layer", "")))
    ]

    if not text_entities or not block_entities:
        logging.info("[PipingNode] 4b 스킵 — 설비 텍스트 또는 블록 없음 (보조 레이어 제외 후)")
        return []

    logging.info(
        "[PipingNode] 4b. 다중객체 위치 매핑 시작 — TEXT:%d, BLOCK:%d (보조 레이어 제외)",
        len(text_entities), len(block_entities),
    )

    score_kwargs = {
        "layer_bonus_config": _PIPING_LAYER_BONUS,
        "max_distance_mm":    _MAPPING_MAX_DIST_MM,
    }

    auto_results: list[dict] = []
    ambiguous_tasks: list[tuple[dict, dict, dict]] = []  # (text_ent, best, second)

    # ── 1차: 규칙 기반 점수 계산 ─────────────────────────────────────────────
    for text_ent in text_entities:
        result = find_best_match(
            text_ent,
            block_entities,
            ambiguity_threshold=_MAPPING_AMBIG_THRESHOLD,
            score_kwargs=score_kwargs,
        )
        if result.best is None:
            continue

        if result.is_ambiguous and result.second is not None:
            ambiguous_tasks.append((text_ent, result.best, result.second))
        else:
            auto_results.append({
                "text_handle":  str(text_ent.get("handle", "")),
                "block_handle": str(result.best.get("handle", "")),
                "label":        _clean_text(text_ent.get("text", "")),
                "score":        result.best_score,
                "method":       "auto",
            })

    logging.info(
        "[PipingNode] 4b 1차 완료 — 자동:%d, sLLM 대기:%d",
        len(auto_results), len(ambiguous_tasks),
    )

    # ── 2차: sLLM fallback (모호 케이스) — 병렬 호출 ────────────────────────
    import asyncio

    _LLM_CONCURRENCY = 8

    async def _resolve_one(
        sem: asyncio.Semaphore,
        text_ent: dict,
        best: dict,
        second: dict,
    ) -> dict | None:
        async with sem:
            try:
                winner_handle = await llm_fallback_resolver(
                    text_ent, best, second, domain_hint="배관"
                )
                return {
                    "text_handle":  str(text_ent.get("handle", "")),
                    "block_handle": winner_handle,
                    "label":        _clean_text(text_ent.get("text", "")),
                    "score":        _MAPPING_AMBIG_THRESHOLD,
                    "method":       "llm_fallback",
                }
            except Exception as exc:
                logging.warning(
                    "[PipingNode] sLLM fallback 실패 (text=%s): %s",
                    text_ent.get("handle"), exc,
                )
                return None

    llm_results: list[dict] = []
    if ambiguous_tasks:
        sem = asyncio.Semaphore(_LLM_CONCURRENCY)
        coros = [
            _resolve_one(sem, t, b, s) for t, b, s in ambiguous_tasks
        ]
        print(f"[PipingNode] 4b sLLM 병렬 호출: {len(coros)}건 (동시 최대 {_LLM_CONCURRENCY})")
        resolved = await asyncio.gather(*coros)
        llm_results = [r for r in resolved if r is not None]

    all_mappings = auto_results + llm_results

    logging.info(
        "[PipingNode] 4b 완료 — 총 %d쌍 (자동:%d, sLLM:%d)",
        len(all_mappings), len(auto_results), len(llm_results),
    )
    return all_mappings


def _clean_text(raw: str) -> str:
    """MTEXT RTF escape 제거 후 실제 텍스트 반환."""
    return re.sub(r"\\[A-Za-z0-9]+;", "", raw).strip()



# ── ActionAgent 결과 변환 헬퍼 ───────────────────────────────────────────────

def _violations_from_action_fixes(fixes: list) -> list[ViolationItem]:
    """ActionAgent LLM 분석 결과 → ViolationItem 형식 변환"""
    return [
        {
            "object_id":       f.get("handle", ""),
            "violation_type":  f.get("action", "ACTION_REQUIRED"),
            "reason":          f.get("reason", ""),
            "legal_reference": "",
            "suggestion":      f.get("reason", ""),
            "current_value":   f.get("layer", ""),
            "required_value":  (f.get("auto_fix") or {}).get("new_layer") or "",
        }
        for f in fixes
    ]


def _pending_from_action_fixes(fixes: list) -> list[PendingFix]:
    """ActionAgent LLM 분석 결과 → PendingFix 형식 변환"""
    return [
        {
            "fix_id":         str(uuid.uuid4()),
            "equipment_id":   f.get("handle", ""),
            "violation_type": f.get("action", "ACTION_REQUIRED"),
            "action":         f.get("action", ""),
            "description":    f.get("reason", ""),
            "proposed_fix":   f.get("auto_fix") or {},
        }
        for f in fixes
    ]
