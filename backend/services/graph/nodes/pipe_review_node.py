"""
File    : backend/services/graph/nodes/pipe_review_node.py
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
    - 2026-04-23 : pending_fixes 는 있는데 violations 가 비는 경우(경로 불일치) → 합성 ViolationItem 으로 정합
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
from backend.services.agents.common.tools.pipe_tools import PIPE_SUB_AGENT_TOOLS
from backend.services.agents.pipe.sub.mapping import MappingAgent
from backend.services.agents.pipe.workflow_handler import PipeWorkflowHandler
from backend.services.graph.prompt_utils import build_memory_prompt_from_state
from backend.services.payload_service import CONTEXT_MODE_FULL_WITH_FOCUS
from backend.services.arch_pipe_layer_split import (
    build_pipe_review_layout,
    entity_layer_role,
)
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

async def pipe_review_node(state: AgentState) -> AgentState:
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
            _sid = state.get("session_id") or (state.get("session_meta") or {}).get("session_id")
            logging.info("[PipeGraph] domain_node(pipe_review) ENTER session=%s", _sid)
            out = await _run_piping(state, db)
            logging.info(
                "[PipeGraph] domain_node(pipe_review) EXIT session=%s step=%s",
                _sid,
                out.get("current_step"),
            )
            return out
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

async def _classify_intent(user_message: str) -> str:
    """사용자 메시지를 분석하여 3대 갈래(answer, review, action)로 분류합니다."""
    system_prompt = """당신은 배관 설비 AI 라우터입니다. 사용자의 요청을 다음 3가지 중 하나로 분류하세요:
- answer: 일반적인 질문, 인사, 시방서 조회, 법규 검색 등 (도면 객체 수정/검토가 아닌 경우)
- review: 도면 전체에 대한 규정 위반 검토, 전수 조사 요청
- action: 특정 객체에 대한 수정, 변경, 이동, 삭제 등 직접적인 액션 지시

응답은 반드시 JSON 형식으로만 하세요: {"intent": "answer" | "review" | "action"}"""

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_message}
    ]
    try:
        # GPT-4o-mini 등 빠른 모델 사용 (response_format 지원)
        res = await llm_service.generate_answer(messages=messages, response_format={"type": "json_object"})
        if isinstance(res, dict):
            return res.get("intent", "answer")
        return "answer"
    except Exception:
        return "answer"

async def _run_piping(state: AgentState, db: AsyncSession) -> AgentState:
    import time as _time
    t0 = _time.time()
    def _lap(label: str, since: float) -> float:
        now = _time.time()
        print(f"[PipingNode TRACK]  {label:<30} {now - since:5.1f}s  (누적 {now - t0:5.1f}s)")
        return now

    message = state.get("user_request") or ""
    history = state.get("recent_chat") or []
    memory_text = build_memory_prompt_from_state(state)

    drawing_data = state.get("drawing_data") or {}
    _fe = drawing_data.get("focus_extraction") or {}
    _n_full = len(drawing_data.get("entities") or drawing_data.get("elements") or [])
    _n_focus = len(_fe.get("entities") or _fe.get("elements") or [])
    logging.info(
        "[PipeGraph] domain_node DWG context_mode=%s full_entities=%s focus_entities=%s",
        drawing_data.get("context_mode"),
        _n_full,
        _n_focus,
    )
    has_drawing = bool(drawing_data.get("entities") or drawing_data.get("elements"))
    current_drawing_id = state.get("current_drawing_id") or ""
    org_id = state.get("org_id")
    rm = state.get("runtime_meta") or {}
    se = state.get("session_extra") or {}
    spec_guid = (
        state.get("spec_guid")
        or rm.get("spec_guid")
        or se.get("spec_guid")
    )
    active_ids = set(state.get("active_object_ids") or [])
    pending_fixes_in = state.get("pending_fixes") or []

    # ── 1. 의도 분석 (Router) ──────────────────────────────────────────
    hint = (str(state.get("intent_hint") or "")).strip()
    if hint == "review":
        intent = "review"
        print("[PipingNode ROUTE] intent_hint=review → 도면검토(/agent/start) 경로 고정")
    else:
        intent = await _classify_intent(message)
        # 기본 user 메시지("전수/부분 검토") — LLM이 answer로만 주는 경우 보정
        if has_drawing and intent == "answer" and message and (
            "전수 검토" in message
            or "전수검토" in message
            or ("도면" in message and "위반" in message and "검토" in message)
            or ("선택" in message and "검토" in message and "객체" in message)
        ):
            intent = "review"
            print(f"[PipingNode ROUTE] 키워드 보정 → review (LLM was answer)")
    print(f"[PipingNode ROUTE] 의도 분류 결과: {intent}")
    lap_t = _lap("1. 의도 분석", t0)

    # ── 2. 갈래별 컨텍스트 준비 ───────────────────────────────────────
    context: dict[str, Any] = {
        "org_id":             org_id,
        "spec_guid":          spec_guid,
        "active_object_ids":  active_ids,
        "retrieved_laws":     list(state.get("retrieved_laws") or []),
        "current_drawing_id": current_drawing_id,
        "drawing_loaded":     has_drawing,
        "pending_fixes":      pending_fixes_in,
        "intent":             intent,
        "user_request":       message,
    }

    raw_layout: str | dict = "{}"
    if has_drawing and intent != "answer":
        # 건축(A-/S-) / 배관(MEP) 분리 — arch는 항상 전체, mep는 포커스·선택 시 축소
        context_mode = drawing_data.get("context_mode")
        focus_entities = (drawing_data.get("focus_extraction") or {}).get("entities")
        if context_mode == CONTEXT_MODE_FULL_WITH_FOCUS and focus_entities:
            split = build_pipe_review_layout(
                drawing_data, focus_entities=list(focus_entities or []), org_id=org_id
            )
        elif active_ids:
            split = build_pipe_review_layout(drawing_data, active_ids=active_ids, org_id=org_id)
        else:
            split = build_pipe_review_layout(drawing_data, org_id=org_id)
        context["layer_role_stats"] = split.get("layer_role_stats") or {}
        raw_layout = split
    else:
        context["layer_role_stats"] = {}

    context["raw_layout_data"] = raw_layout
    context["drawing_data"] = drawing_data

    # ── 3+4b. 매핑 로직 (Answer면 생략) — 이름 매핑과 위치 매핑 병렬 실행 ────────
    if has_drawing and intent != "answer":
        import asyncio as _asyncio

        # Fast mode 결정: Action 요청, 또는 선택 객체 1~49개면 LLM fallback 생략
        should_fast_map = (intent == "action") or (0 < len(active_ids) < 50)
        if should_fast_map:
            print(f"[PipingNode MAP] Fast Mode (intent={intent}, active_n={len(active_ids)}) → LLM fallback 생략")

        session_id = str(state.get("session_id") or "")

        # 이름 매핑(sync, DB 별도 엔진)과 위치 매핑(async LLM)을 병렬로 실행해 대기 시간 단축
        def _do_name_mapping() -> dict:
            mapper = MappingAgent(org_id=org_id, db=db)
            return mapper.execute(drawing_data)

        mapping_result, obj_mappings = await _asyncio.gather(
            _asyncio.to_thread(_do_name_mapping),
            _run_object_mapping(drawing_data, session_id, db, fast_mode=should_fast_map),
        )

        context["mapping_table"]   = mapping_result
        context["style_map"]       = mapping_result.get("style_map", {})
        context["entity_type_map"] = mapping_result.get("entity_type_map", {})
        context["is_mapped"]       = True
        context["object_mapping"]  = obj_mappings
        lap_t = _lap("3+4b. 이름/위치 매핑 병렬", lap_t)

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
        tools=PIPE_SUB_AGENT_TOOLS,
        tool_choice="auto",
    )
    lap_t = _lap("5. LLM 도구 선택", lap_t)

    # LLM이 도구 없이 텍스트로 직접 응답한 경우 → 그대로 반환 (일반 대화·answer에 적합)
    if isinstance(tool_calls, str) and tool_calls.strip():
        logging.info(
            "[PipingDebug] direct text answer (no tool) intent=%s chars=%s",
            intent,
            len(tool_calls.strip()),
        )
        return _format_state(state, [{"agent": "direct", "result": tool_calls.strip()}])

    if not isinstance(tool_calls, list) or not tool_calls:
        # 일반 인사/단순 대화 → RAG 없이 직접 LLM 답변 (빠름)
        if intent == "answer" and _is_casual_message(message):
            logging.info("[PipingNode] casual message detected, direct LLM answer (no RAG)")
            direct = await llm_service.generate_answer(
                messages=[
                    {"role": "system", "content": "당신은 친절한 배관 설비 전문 AI 어시스턴트입니다. 짧고 자연스럽게 대화하세요."},
                    *([{"role": "user", "content": message}]),
                ],
            )
            if isinstance(direct, str) and direct.strip():
                return _format_state(state, [{"agent": "direct", "result": direct.strip()}])
        logging.warning(
            "[PipingNode] LLM tool 미선택, fallback 적용 (drawing=%s intent=%s)",
            has_drawing,
            intent,
        )
        tool_calls = [_make_fallback_call(message, has_drawing, intent, list(active_ids))]

    tool_names = [c["function"]["name"] for c in tool_calls]
    print(f"[PipingNode TRACK]  선택된 tool: {tool_names}")

    # 6. Tool 실행 (WorkflowHandler)
    workflow        = PipeWorkflowHandler(session=context, db=db)
    workflow_results= await workflow.handle_tool_calls(tool_calls, context)
    for _b in workflow_results or []:
        _an = _b.get("agent")
        logging.info(
            "[PipingDebug] workflow block agent=%s (intent=%s has_drawing=%s)",
            _an,
            intent,
            has_drawing,
        )
    lap_t = _lap(f"6. Tool 실행 ({','.join(tool_names)})", lap_t)

    # 7. 결과 → AgentState 변환 후 반환
    result = _format_state(state, workflow_results)
    print(f"[PipingNode TRACK] ■ pipe_review_node 총 {_time.time() - t0:.1f}s")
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

    dd = context.get("drawing_data") or {}
    focus_ctx = ""
    if dd.get("context_mode") == CONTEXT_MODE_FULL_WITH_FOCUS:
        fe = dd.get("focus_extraction") or {}
        n = int(fe.get("entity_count") or 0)
        focus_ctx = (
            f"\n\n[도면 컨텍스트] JSON에 `entities`는 전체 도면, `focus_extraction`은 사용자가 선택한 구간 스냅샷"
            f"({n}엔티티)입니다. 위반·수정 판단은 active_object_ids·focus_extraction을 우선하고, "
            f"주변·연결 관계는 전체 entities에서 확인하세요."
        )

    intent = context.get("intent") or "answer"
    intent_line = (
        "사용자 의도(라우터): 일반 Q&A/인사/규정 조회 — "
        "인사나 일상 대화(안녕, 고마워 등)에는 도구 없이 직접 짧은 텍스트로만 답하세요. "
        "배관 법규·시방서·설계 기준 등 기술 질문이면 call_query_agent를 쓰세요. "
        "call_review_agent(전수 검토)는 ‘도면 검토/위반/전수’를 명시할 때만 쓰세요."
        if intent == "answer"
        else
        f"사용자 의도(라우터): {intent} — review면 전수/위반 분석, action이면 call_action_agent로 선택 객체 수정 검토."
    )

    lrs = context.get("layer_role_stats") or {}
    arch_n = lrs.get("arch_entities", 0)
    mep_n = lrs.get("mep_review_entities", 0)
    aux_n = lrs.get("aux_skipped", 0)
    split_line = (
        f"\n\n[레이어 분리(건축↔배관)] arch(건축·구조 A-/S-) 엔티티 {arch_n}개는 참고 기준, "
        f"배관·검토 대상 mep {mep_n}개(보조 레이어 {aux_n}개는 검토·매핑에서 제외). "
        f"call_review_agent는 배관(mep) 정합을 검사하고, 건축(arch)과의 이격·관통·층·방화는 arch_reference를 기준으로 판단."
        if (arch_n or mep_n)
        else ""
    )
    extra_layout = ""
    rld = context.get("raw_layout_data")
    if isinstance(rld, dict):
        pairs = (rld.get("spatial_hints") or {}).get("pairs") or []
        if pairs:
            extra_layout += (
                f"\n[기하 힌트] MEP–건축 bbox 근접 후보 {len(pairs)}개 — "
                "raw_layout_data.spatial_hints.pairs(도면 좌표, 단위는 drawing_unit). "
            )
        lroles = rld.get("layer_roles")
        if isinstance(lroles, dict) and lroles:
            extra_layout += f"레이어→역할 요약 {len(lroles)}개 — raw_layout_data.layer_roles."

    return (
        f"당신은 20년 경력의 기계설비/배관 전문 엔지니어 AI 에이전트입니다.\n"
        f"{intent_line}\n"
        f"현재 상태: {drawing_status} | {mapping_status} | {pending_status}"
        f"{split_line}"
        f"{extra_layout}"
        f"{drawing_id_hint}"
        f"{focus_ctx}"
        f"{equipment_hint}"
        f"{pending_hint}"
        f"\n\n[대화 메모리]\n{memory_text}"
        f"\n\n[도구 선택 기준]\n"
        f"- call_query_agent  : 시방서·규정·기준 정보 조회 요청\n"
        f"- call_review_agent : 도면 검토 및 위반사항 분석 요청\n"
        f"  ※ target_id: 설비 id 하나, 또는 'ALL'. 사용자가 드로잉에서 객쳐만 골랐으면 "
        f"컨텍스트의 raw_layout_data가 그 엔티티만 담는 경우가 있으니 ALL로 둬도 그 범위만 검토됨.\n"
        f"- call_action_agent : 수정 지시 실행. 사용자가 원본 도면을 '수정', '변경', '교체', '옮기기' 등을 요청하면 즉시 이 도구를 사용하여 수정 명령을 생성하세요.\n"
        f"  * 중요: 현재 선택된 객체({len(context.get('active_object_ids') or [])}개)가 있다면 이 도구를 사용하여 즉시 수정을 판단하세요.\n\n"
        f"[답변 형식] 도구 없이 직접 답할 때는 마크다운(### 소제목, - 글머리, **강조**)으로, "
        f"조항을 `---` 한 줄로만 이어 붙이지 말고 소제목·목록으로 구분하세요.\n\n"
        f"반드시 하나의 도구를 선택하세요."
    )


# ── RAG/직접응답 출처 (사용자 답변·API 메타) — 본문 끝은 한 줄 요약으로 유지

def _chunk_to_meta_row(r: dict) -> dict[str, Any]:
    src = (r.get("source") or "permanent") or "permanent"
    return {
        "source": str(src),
        "source_label": "영구_시방_DB" if src == "permanent" else "임시_시방_DB",
        "doc_name": str(r.get("doc_name") or "").strip() or "—",
        "document_id": str(r.get("document_id") or ""),
        "chunk_index": r.get("chunk_index"),
        "domain": str(r.get("domain") or ""),
        "category": str(r.get("category") or ""),
    }


def _citation_line_from_rows(rows: list[dict], *, max_show: int = 3) -> str:
    """채팅에 붙이는 [출처] 한 줄: 문서명#청크, 최대 max_show + 건수."""
    if not rows:
        return ""
    show = rows[:max_show]
    parts: list[str] = []
    for m in show:
        name = (m.get("doc_name") or "—")[:48]
        idx = m.get("chunk_index", "-")
        parts.append(f"«{name}»#{idx}")
    more = f" +{len(rows) - len(show)}" if len(rows) > len(show) else ""
    return " · ".join(parts) + more


def _retrieval_block_compact(meta_rows: list[dict]) -> dict[str, Any]:
    """DB/response_meta — 긴 store 설명·전체 chunk 나열 대신 요약+소량 refs."""
    n = len(meta_rows)
    first = meta_rows[:4]
    return {
        "n_chunks": n,
        "summary": _citation_line_from_rows(meta_rows, max_show=3)
        + (f" (총{n}건)" if n else ""),
        "refs": [
            {
                "doc": m.get("doc_name", "")[:80],
                "i": m.get("chunk_index"),
                "db": m.get("source_label", ""),
            }
            for m in first
        ],
    }


def _format_rag_footer(rows: list[dict], *, n_chunks: int) -> str:
    """RAG(시방 질의) 응답 끝 — 짧은 출처 한 줄."""
    if n_chunks <= 0:
        return "\n\n---\n[출처] RAG: 일치 시방 청크 없음(요약/직답일 수 있음)."
    line = _citation_line_from_rows(rows, max_show=3).strip()
    if not line:
        return f"\n\n---\n[출처] 시방RAG (총{n_chunks}건, 문서 메타 생략)."
    return f"\n\n---\n[출처] 시방RAG {line} (총{n_chunks}건)."


def _format_direct_footer() -> str:
    return "\n\n---\n[출처] 벡터DB 미검색·LLM 직답."


def _format_review_rag_footer(rag_refs: list[Any]) -> str:
    rows = [_chunk_to_meta_row(x) for x in (rag_refs or []) if isinstance(x, dict)]
    if not rows:
        return "\n\n---\n[출처] 시방RAG: 참고 청크 없음"
    return f"\n\n---\n[출처] 검토 참고 {_citation_line_from_rows(rows, max_show=3)} (총{len(rows)}건)"


def _lines_to_bullet_block(p: str) -> str:
    """
    시방 한 덩어리: 줄 앞 (1)·마.·- 항목 등을 마크다운 리스트/강조로 맞춤.
    """
    p = p.strip()
    if not p:
        return p
    lines = re.split(r"\r?\n", p)
    out: list[str] = []
    for line in lines:
        t = line.strip()
        if not t:
            out.append("")
            continue
        if t.startswith(("-", "*", "•")):
            t = t.replace("•", "-", 1) if t.startswith("•") else t
            if not t.startswith("-"):
                t = f"- {t[1:].strip()}" if t[:1] in "*•" else t
            out.append(t)
            continue
        m = re.match(r"^([가-힣])[\.\:]\s+(.+)$", t)
        if m and len(m.group(1)) == 1:
            out.append(f"- **{m.group(1)}.** {m.group(2).strip()}")
            continue
        m2 = re.match(r"^\((\d+)\)\s*(.+)$", t)
        if m2:
            out.append(f"- **({m2.group(1)})** {m2.group(2).strip()}")
            continue
        m3 = re.match(r"^(\d{1,2})[\).]\s+(.+)$", t)
        if m3:
            out.append(f"- **{m3.group(1)}.** {m3.group(2).strip()}")
            continue
        m4 = re.match(r"^-\s*\((\d+)\)\s*(.+)$", t)
        if m4:
            out.append(f"- **({m4.group(1)})** {m4.group(2).strip()}")
            continue
        m5 = re.match(r"^-\s+(\d+[\).])\s*(.+)$", t)
        if m5:
            out.append(f"- **{m5.group(1)}** {m5.group(2).strip()}")
            continue
        out.append(t)
    # 빈 행이 과하면 정리
    return "\n".join(out)


def _spec_text_to_readable_markdown(s: str) -> str:
    """
    `---` 로 이어 붙은 시방/규정 덩어리 → 제목(###)+목록/문단.
    (LLM 직답·청크 본문 공통)
    """
    if not s or not s.strip():
        return s
    s = s.strip()
    parts = re.split(r"(?:\r?\n)\s*---\s*(?:\r?\n)?|\n\s*---\s*\n|\s+---\s+|\n---\n", s)
    parts = [p.strip() for p in parts if p.strip()]
    if not parts:
        return s
    if len(parts) == 1:
        return _lines_to_bullet_block(parts[0])
    blocks: list[str] = [f"### {i} · 요약\n\n{_lines_to_bullet_block(p)}" for i, p in enumerate(parts, 1)]
    return "\n\n".join(blocks)


def _rag_chunks_to_readable_markdown(chunks: list[dict], *, max_chunks: int = 5) -> str:
    """RAG 청크 리스트 → 제목(####)+본문(가독성 정리)."""
    out_parts: list[str] = []
    n = 0
    for r in chunks:
        if not isinstance(r, dict):
            continue
        content = (r.get("content") or "").strip()
        if not content:
            continue
        n += 1
        if n > max_chunks:
            break
        name = (r.get("doc_name") or f"시방 발췌 {n}").strip()
        if len(name) > 100:
            name = name[:97] + "…"
        inner = (
            _spec_text_to_readable_markdown(content) if ("---" in content) else _lines_to_bullet_block(content)
        )
        out_parts.append(f"#### {name}\n\n{inner}")
    if not out_parts:
        return "관련 시방 조항을 찾지 못했습니다."
    return "\n\n".join(out_parts)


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
    response_meta: dict[str, Any]     = {}

    for block in (workflow_results if isinstance(workflow_results, list) else []):
        agent  = block.get("agent")
        result = block.get("result")

        # ── query 결과 ────────────────────────────────────────────────────
        if agent == "query" and isinstance(result, list):
            ch_list = [r for r in result if isinstance(r, dict) and (r.get("content") or "").strip()]
            final_message = _rag_chunks_to_readable_markdown(ch_list) if ch_list else "관련 시방 조항을 찾지 못했습니다."
            current_step   = "query_completed"
            retrieved_laws = _to_law_references(result)
            meta_rows = [_chunk_to_meta_row(r) for r in result if isinstance(r, dict)]
            final_message += _format_rag_footer(meta_rows, n_chunks=len(result))
            response_meta = {
                "answer_type": "rag_query",
                "used_rag": bool(result),
                "retrieval": _retrieval_block_compact(meta_rows),
            }

        # ── review 결과 ───────────────────────────────────────────────────
        elif agent == "review" and isinstance(result, dict):
            report = result.get("report") or {}
            fixes  = result.get("fixes")  or []
            items  = report.get("items")  or []
            rag_refs = result.get("rag_references") or []

            violations    = _violations_from_items(items)
            pending_fixes = _build_pending_fixes(fixes, items, retrieved_laws)
            suggestions   = [f["description"] for f in pending_fixes if f.get("description")]
            referenced_laws = list({
                v.get("legal_reference", "")
                for v in violations if v.get("legal_reference")
            })
            total         = report.get("total_violations", len(violations))
            final_message = (
                f"배관 검토 완료: 위반 {total}건. "
                "수정 항목을 확인하고 적용할 항목을 선택하세요."
            ) + _format_review_rag_footer(rag_refs)
            current_step  = "pending_fix_review"
            rmeta = [_chunk_to_meta_row(x) for x in rag_refs if isinstance(x, dict)]
            response_meta = {
                "answer_type": "review",
                "used_rag": bool(rmeta),
                "retrieval": _retrieval_block_compact(rmeta),
            }

        # ── action 결과 (LLM 선택 객체 분석) ────────────────────────────────
        elif agent == "action" and isinstance(result, dict):
            action_fixes  = result.get("fixes") or []
            violations    = _violations_from_action_fixes(action_fixes)
            pending_fixes = _pending_from_action_fixes(action_fixes)
            suggestions   = [f["description"] for f in pending_fixes if f.get("description")]
            referenced_laws = []
            final_message = result.get("message", "선택 객체 수정 분석이 완료되었습니다.")
            final_message += "\n\n---\n[출처] 액션 분석(시방RAG 미호출)"
            current_step  = "pending_fix_review"
            response_meta = {
                "answer_type": "action_suggestion",
                "used_rag": False,
            }
            
        # ── cad_info 결과 ─────────────────────────────────────────────────
        elif agent == "cad_info":
            final_message = f"CAD 객체 정보 조회 결과:\n{result}"
            current_step = "agent_completed"
            response_meta = {
                "answer_type": "cad_entity_lookup",
                "used_rag": False,
            }

        # ── 직접 텍스트 응답 (일반 대화) ──────────────────────────────────
        elif agent == "direct" and isinstance(result, str):
            final_message = _spec_text_to_readable_markdown(result) + _format_direct_footer()
            current_step = "agent_completed"
            response_meta = {
                "answer_type": "llm_direct",
                "used_rag": False,
                "note": "RAG 미사용·직답",
            }

    if not final_message:
        final_message = "처리가 완료되었습니다."
        if not response_meta:
            response_meta = {"answer_type": "empty", "used_rag": False}

    wf = [
        b.get("agent")
        for b in (workflow_results or [])
        if isinstance(b, dict) and b.get("agent")
    ]
    if wf:
        response_meta = {**response_meta, "invoked_workflow": wf}

    if (not violations) and pending_fixes:
        violations = _violations_from_pending_fixes(pending_fixes)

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
        "response_meta":      response_meta,
    }


# ── 변환 헬퍼 ────────────────────────────────────────────────────────────────

def _to_law_references(query_result: list[dict]) -> list[LawReference]:
    """QueryAgent 반환값 → AgentState LawReference 형식 변환"""
    refs: list[LawReference] = []
    for r in query_result:
        rid = r.get("id")
        entry: LawReference = {
            "chunk_id":        str(rid) if rid is not None else str(r.get("section_id") or r.get("chunk_index") or ""),
            "document_id":     str(r.get("document_id") or ""),
            "legal_reference": str(r.get("section_id") or r.get("doc_name") or ""),
            "snippet":         str(r.get("content") or ""),
            "score":           float(r.get("score") or 0.0),
            "source_type":     str(r.get("source") or "permanent"),
        }
        if isinstance(rid, int):
            entry["document_chunk_id"] = rid
        refs.append(entry)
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


def _violations_from_pending_fixes(pending: list) -> list[ViolationItem]:
    """수정 대기(pending_fixes)만 있고 Report violations 가 비는 경우 UI/CAD·로그 정합용."""
    out: list[ViolationItem] = []
    for f in pending or []:
        if not isinstance(f, dict):
            continue
        eid = str(f.get("equipment_id") or "")
        vtype = str(f.get("violation_type") or "")
        desc = str(f.get("description") or "")
        out.append({
            "object_id": eid,
            "violation_type": vtype,
            "reason": desc or (f"{vtype} (수정 대기)" if vtype else "수정 대기 항목"),
            "legal_reference": "",
            "suggestion": desc,
            "current_value": "",
            "required_value": "",
        })
    return out


def _ref_chunk_id_for_violation(
    violation: dict,
    laws: list[LawReference],
) -> int | None:
    ref = (violation.get("reference_rule") or "").strip()
    if not ref:
        return None
    for law in laws or []:
        lr = (law.get("legal_reference") or "").strip()
        if not lr or (lr not in ref and ref not in lr):
            continue
        dcid = law.get("document_chunk_id")
        if isinstance(dcid, int):
            return dcid
        ck = law.get("chunk_id")
        if isinstance(ck, str) and ck.isdigit():
            return int(ck)
    return None


def _build_pending_fixes(
    fixes: list,
    violation_items: list,
    retrieved_laws: list[LawReference] | None = None,
) -> list[PendingFix]:
    """RevisionAgent fixes → AgentState PendingFix 형식 변환 (HITL용)"""
    laws = retrieved_laws or []
    violation_map = {item.get("equipment_id"): item for item in violation_items}
    result: list[PendingFix] = []
    for fix in fixes:
        eq_id    = fix.get("equipment_id", "")
        proposed = fix.get("proposed_fix") or {}
        action   = proposed.get("action", "")
        violation= violation_map.get(eq_id, {})
        ref_cid  = _ref_chunk_id_for_violation(violation, laws)
        row: PendingFix = {
            "fix_id":         str(uuid.uuid4()),
            "equipment_id":   eq_id,
            "violation_type": str(violation.get("violation_type", "")),
            "action":         str(action.value if hasattr(action, "value") else action),
            "description":    str(
                violation.get("reason", "") or proposed.get("reason", "")
            ),
            "proposed_fix":   proposed,
        }
        if ref_cid is not None:
            row["reference_chunk_id"] = ref_cid
        result.append(row)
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


_CASUAL_RE = re.compile(
    r"^[\s!?.]*"
    r"(안녕|하이|hi|hello|반가워|반갑|고마워|감사|ㅎㅇ|ㅋ+|ㅠ+|ㅎ+|헬로|잘있어|bye|바이|"
    r"괜찮아|잘부탁|잘 부탁|맞아|그래|응|네|아니|알겠|좋아|오케이|ok|okay|"
    r"수고|수고해|잠깐|잠시만|이봐|여보세요|뭐야|뭐임|뭐에요|어|오|아)"
    r"[\s!?.]*$",
    re.IGNORECASE,
)

def _is_casual_message(message: str) -> bool:
    return bool(_CASUAL_RE.match((message or "").strip())) and len((message or "").strip()) < 30


def _make_fallback_call(
    message: str,
    has_drawing: bool = False,
    intent: str = "answer",
    active_ids: list[str] | None = None,
) -> dict:
    """LLM이 tool을 선택하지 않을 경우 fallback.
    - intent=answer: 시방/일반 질의(call_query) — 도면이 있어도 전수 검토로 끌고 가지 않음
    - intent=review + 도면: call_review. layout은 위에서 active_ids에 맞게 이미 축소됨.
      target_id: 선택 1개면 해당 handle(또는 id), 0/복수면 ALL(복수 시 본문은 선택 엔티티만 포함).
    - 그 외(도면만, review 외): query 우선(안전)
    """
    ids = [str(x) for x in (active_ids or []) if x]
    if intent == "answer":
        return {
            "function": {
                "name": "call_query_agent",
                "arguments": json.dumps(
                    {"query": message or "배관 시방/규정 질의"}, ensure_ascii=False
                ),
            }
        }
    if has_drawing and intent == "review":
        if len(ids) == 1:
            tid = ids[0]
        else:
            tid = "ALL"
        return {
            "function": {
                "name": "call_review_agent",
                "arguments": json.dumps({"target_id": tid}, ensure_ascii=False),
            }
        }
    if has_drawing and intent == "action":
        return {
            "function": {
                "name": "call_action_agent",
                "arguments": json.dumps({}, ensure_ascii=False),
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
    fast_mode: bool = False,
) -> list[dict]:
    """
    도면 내 TEXT/MTEXT 엔티티와 BLOCK 엔티티를 공간적으로 매핑합니다.

    1차: 거리·회전각·레이어 가중치 점수 → 자동 확정
    2차: 모호 케이스(점수 차 ≤ 10) → sLLM 최종 판단

    결과를 cad_entities.properties 에 저장하고
    매핑 목록 [{"text_handle", "block_handle", "label", "score", "method"}, ...] 를 반환합니다.
    """
    from backend.services.agents.pipe.sub.mapping import _is_ignored_layer

    raw_entities: list = (
        drawing_data.get("entities") or drawing_data.get("elements") or []
    )
    text_entities = [
        e for e in raw_entities
        if e.get("type") in ("TEXT", "MTEXT")
        and not _is_ignored_layer(str(e.get("layer", "")))
        and entity_layer_role(e) != "arch"
    ]
    block_entities = [
        e for e in raw_entities
        if e.get("type") == "BLOCK"
        and not _is_ignored_layer(str(e.get("layer", "")))
        and entity_layer_role(e) != "arch"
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
    # 전수 검토 시 도면 엔티티가 많으면 모호 매핑 LLM fallback을 건너뜀 (응답 시간 보호)
    _MAX_ENTITIES_FOR_LLM_FALLBACK = 300
    if len(raw_entities) > _MAX_ENTITIES_FOR_LLM_FALLBACK and not fast_mode:
        print(f"[PipingNode] 4b 대형 도면({len(raw_entities)}개 > {_MAX_ENTITIES_FOR_LLM_FALLBACK}) → LLM fallback 생략(자동 매핑만)")
        fast_mode = True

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
    if ambiguous_tasks and not fast_mode:
        sem = asyncio.Semaphore(_LLM_CONCURRENCY)
        coros = [
            _resolve_one(sem, t, b, s) for t, b, s in ambiguous_tasks
        ]
        print(f"[PipingNode] 4b sLLM 병렬 호출: {len(coros)}건 (동시 최대 {_LLM_CONCURRENCY})")
        resolved = await asyncio.gather(*coros)
        llm_results = [r for r in resolved if r is not None]
    elif ambiguous_tasks and fast_mode:
        print(f"[PipingNode] 4b Fast Mode: 모호한 {len(ambiguous_tasks)}건에 대해 LLM fallback 생략 (자동 매핑만 반환)")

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
    """ActionAgent LLM 분석 결과 → PendingFix 형식 변환 (modification_tier·auto_fix → proposed_fix)"""
    from backend.services.cad_modification_tiers import infer_modification_tier

    out: list[PendingFix] = []
    for f in fixes:
        af = dict(f.get("auto_fix") or {})
        t = f.get("modification_tier")
        if t in (1, 2, 3, 4):
            af["modification_tier"] = int(t)
        elif "modification_tier" not in af:
            af["modification_tier"] = infer_modification_tier(af, f.get("action"))
        act = (f.get("action") or af.get("type") or "")
        out.append({
            "fix_id":         str(uuid.uuid4()),
            "equipment_id":   f.get("handle", ""),
            "violation_type": f.get("action", "ACTION_REQUIRED"),
            "action":         str(act),
            "description":    f.get("reason", ""),
            "proposed_fix":   af,
        })
    return out
