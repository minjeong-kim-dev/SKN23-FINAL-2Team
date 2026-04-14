"""
File    : backend/services/graph/nodes/review_agent_template.py
Author  : 양창일
Create  : 2026-04-14
Description : LangGraph 기반 도면 법규 검토 공통 에이전트 노드 템플릿

Modification History :
    - 2026-04-14 (양창일) : 공통 에이전트 노드 템플릿 초기 구조 작성
    - 2026-04-14 (양창일) : LangGraph 실연결을 위한 실제 review_agent_node 구현 정리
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
    violations: list[ViolationItem] = Field(
        default_factory=list,
        description="위반 상세 항목 리스트",
    )
    suggestions: list[str] = Field(
        default_factory=list,
        description="사용자에게 제시할 수정 제안 목록",
    )
    referenced_laws: list[str] = Field(
        default_factory=list,
        description="최종 판단에 사용한 법규 참조명 목록",
    )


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


def build_system_prompt(state: AgentState) -> str:
    domain_type = state["session_meta"]["domain_type"]
    domain_name = DOMAIN_LABELS.get(domain_type, domain_type)
    return SYSTEM_PROMPT_TEMPLATE.format(domain_name=domain_name)


def build_user_prompt(state: AgentState) -> str:
    user_request = state.get("user_request", "")
    drawing_text = format_drawing_data(state.get("drawing_data", {}))
    laws_text = format_retrieved_laws(state.get("retrieved_laws", []))
    active_object_ids = state.get("active_object_ids", [])

    return f"""
사용자 요청:
{user_request}

현재 검토 대상 객체 ID:
{json.dumps(active_object_ids, ensure_ascii=False)}

도면 데이터:
{drawing_text}

검색된 관련 법규:
{laws_text}

위 정보를 바탕으로 위반 여부를 판단하고 ReviewResult 형식으로 반환하세요.
"""


async def review_agent_node(state: AgentState) -> AgentState:
    
    llm = ChatOpenAI(
        model="gpt-4o-mini", # 테스트용으로 빠르고 저렴한 mini 추천
        temperature=0,
        api_key=os.getenv("OPENAI_API_KEY") # .env에서 키 읽어오기
        # base_url은 지웁니다 (기본값인 OpenAI 공식 서버로 날아감)
    ).with_structured_output(ReviewResult)

    messages = [
        {"role": "system", "content": build_system_prompt(state)},
        {"role": "user", "content": build_user_prompt(state)},
    ]

    result: ReviewResult = await llm.ainvoke(messages)

    updated_state: AgentState = {
        **state,
        "review_result": {
            **result.model_dump(),
            "final_message": state["review_result"].get("final_message", ""),
        },
        "current_step": "review_completed",
    }

    if not updated_state["review_result"]["final_message"]:
        if result.is_violation:
            updated_state["review_result"]["final_message"] = "법규 검토 결과 위반 가능 항목이 확인되었습니다."
        else:
            updated_state["review_result"]["final_message"] = "법규 검토 결과 주요 위반 항목이 확인되지 않았습니다."

    return updated_state
