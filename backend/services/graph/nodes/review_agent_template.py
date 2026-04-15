"""
File    : backend/services/graph/nodes/review_agent_template.py
Author  : 양창일
Create  : 2026-04-14
Description : LangGraph 기반 도면 법규 검토 공통 에이전트 노드 템플릿

Modification History :
    - 2026-04-14 (양창일) : 공통 에이전트 노드 템플릿 초기 구조 작성
    - 2026-04-14 (양창일) : LangGraph 실연결을 위한 실제 review_agent_node 구현 정리
    - 2026-04-15 (양창일) : summary_text 와 recent_chat 기반 메모리 프롬프트 주입 구조 반영
"""

from __future__ import annotations

import json
from typing import Any

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from backend.core.config import settings
from backend.services.graph.state import AgentState


class ViolationItem(BaseModel):
    object_id: str = Field(default="", description="위반 대상 CAD 객체 ID")
    violation_type: str = Field(default="", description="위반 유형 코드 또는 이름")
    reason: str = Field(default="", description="위반 사유 설명")
    legal_reference: str = Field(default="", description="판단 근거가 된 법규 참조명")
    suggestion: str = Field(default="", description="수정 또는 보완 제안")
    current_value: str = Field(default="", description="현재 도면 값")
    required_value: str = Field(default="", description="기준 또는 요구 값")


class ReviewResult(BaseModel):
    is_violation: bool = Field(..., description="위반 사항 존재 여부")
    violations: list[ViolationItem] = Field(default_factory=list, description="위반 상세 항목 리스트")
    suggestions: list[str] = Field(default_factory=list, description="사용자에게 제시할 수정 제안 목록")
    referenced_laws: list[str] = Field(default_factory=list, description="최종 판단에 사용한 법규 참조명 목록")


DOMAIN_LABELS: dict[str, str] = {
    "arch": "건축",
    "elec": "전기",
    "fire": "소방",
    "pipe": "배관",
}


SYSTEM_PROMPT_TEMPLATE = """
여기에 [{domain_name}] 세부 검토 기준 프롬프트를 작성하세요.

공통 가이드:
- 입력된 drawing_data 와 retrieved_laws 만을 근거로 판단하세요.
- 아래 메모리 섹션의 summary_text 와 recent_chat 을 참고해 문맥을 유지하세요.
- 근거가 부족하면 추측하지 말고 확인 필요 항목으로 정리하세요.
- 결과는 반드시 ReviewResult 스키마에 맞춰 구조화해서 반환하세요.
- referenced_laws 에는 실제로 참조한 법규명만 넣으세요.
"""


def format_drawing_data(drawing_data: dict[str, Any]) -> str:
    if not drawing_data:
        return "{}"
    return json.dumps(drawing_data, ensure_ascii=False, indent=2)


def format_retrieved_laws(retrieved_laws: list[dict[str, Any]]) -> str:
    if not retrieved_laws:
        return "[]"

    compact_laws: list[dict[str, Any]] = []
    for law in retrieved_laws:
        compact_laws.append(
            {
                "legal_reference": law.get("legal_reference", ""),
                "snippet": law.get("snippet", ""),
                "source_type": law.get("source_type", ""),
                "score": law.get("score", 0.0),
                "document_id": law.get("document_id", ""),
                "chunk_id": law.get("chunk_id", ""),
            }
        )
    return json.dumps(compact_laws, ensure_ascii=False, indent=2)


def build_memory_prompt(state: AgentState) -> str:
    summary_text = (state.get("summary_text") or "").strip()
    recent_chat = (state.get("recent_chat") or "").strip()
    parts: list[str] = []
    if summary_text:
        parts.append(f"[누적 요약]\n{summary_text}")
    if recent_chat:
        parts.append(f"[최근 대화 원문]\n{recent_chat}")
    if not parts:
        return "[대화 메모리]\n아직 저장된 과거 대화가 없습니다."
    return "\n\n".join(parts)


def build_system_prompt(state: AgentState) -> str:
    domain_type = state["session_meta"]["domain_type"]
    domain_name = DOMAIN_LABELS.get(domain_type, domain_type)
    return SYSTEM_PROMPT_TEMPLATE.format(domain_name=domain_name)


def build_user_prompt(state: AgentState) -> str:
    user_request = state.get("user_request", "")
    drawing_text = format_drawing_data(state.get("drawing_data", {}))
    laws_text = format_retrieved_laws(state.get("retrieved_laws", []))
    active_object_ids = state.get("active_object_ids", [])
    memory_text = build_memory_prompt(state)

    return f"""
사용자 요청:
{user_request}

현재 검토 대상 객체 ID:
{json.dumps(active_object_ids, ensure_ascii=False)}

세션 메모리:
{memory_text}

도면 데이터:
{drawing_text}

검색된 관련 법규:
{laws_text}

위 정보를 바탕으로 위반 여부를 판단하고 ReviewResult 형식으로 반환하세요.
"""


async def review_agent_node(state: AgentState) -> AgentState:
    llm = ChatOpenAI(
        model="qwen3.5-27b-qlora",
        temperature=0,
        base_url=settings.VLLM_SERVER_URL,
        api_key=settings.VLLM_API_KEY,
    ).with_structured_output(ReviewResult)

    messages = [
        {"role": "system", "content": build_system_prompt(state)},
        {"role": "user", "content": build_user_prompt(state)},
    ]

    result: ReviewResult = await llm.ainvoke(messages)

    final_message = state["review_result"].get("final_message", "")
    if not final_message:
        if result.is_violation:
            final_message = "법규 검토 결과 위반 가능 항목이 확인되었습니다."
        else:
            final_message = "법규 검토 결과 주요 위반 항목이 확인되지 않았습니다."

    updated_state: AgentState = {
        **state,
        "review_result": {
            **result.model_dump(),
            "final_message": final_message,
        },
        "assistant_response": final_message,
        "current_step": "review_completed",
    }
    return updated_state
