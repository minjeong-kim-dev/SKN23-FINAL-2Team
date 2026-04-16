"""
File    : backend/services/agents/common/tools.py
Author  : 송주엽
Create  : 2026-04-16
Description : 전 도메인(건축/배관/전기/소방 등)이 공통으로 사용하는 LangChain @tool 함수 모음.
              각 도메인 에이전트는 이 파일에서 필요한 tool 을 import 하여
              자신의 TOOLS 리스트에 추가하면 됩니다.

              ── 사용법 (각 도메인 graph 파일) ──────────────────────────────
              from backend.services.agents.common.tools import (
                  search_law_tool,
                  get_cad_entity_info_tool,
              )

              # 도메인 전용 tool 과 합쳐서 바인딩
              TOOLS = [search_law_tool, get_cad_entity_info_tool, my_domain_tool]
              ────────────────────────────────────────────────────────────────

Modification History :
    - 2026-04-16 (송주엽) : 공통 tool 모듈 최초 작성
                            search_law_tool / get_cad_entity_info_tool /
                            resolve_ambiguous_mapping_tool 구현
"""

from __future__ import annotations

import json
import logging

from langchain_core.tools import tool

logger = logging.getLogger(__name__)


# =========================================================
# 1. 법규 검색 Tool (도메인 공통)
# =========================================================
@tool
def search_law_tool(query: str, domain: str = "") -> str:
    """
    법규·기준 정보를 검색합니다.

    Args:
        query  : 검색 키워드 (예: "배관 경사 기준", "방화구획 면적")
        domain : 도메인 힌트 (예: "piping", "arch", "elec", "fire").
                 지정하면 해당 도메인 관련 법규를 우선 검색합니다.

    Returns:
        검색된 법규 텍스트 (str)

    실제 프로젝트에서는 아래 부분을 RAG / DB 검색 로직으로 교체하세요.
    """
    try:
        from backend.services.vector_service import VectorService
        results = VectorService().search(query, top_k=3, filter_domain=domain or None)
        if results:
            return "\n".join(r.get("content", "") for r in results)
    except Exception as exc:  # noqa: BLE001
        logger.debug("[search_law_tool] VectorService 미사용, 더미 반환: %s", exc)

    # ── 더미 응답 (실제 RAG 연결 전까지) ─────────────────────────────────────
    return (
        f"[법규 검색 결과 — query: {query!r}, domain: {domain!r}]\n"
        "- 건축법 시행령 제61조: 복도 폭 1,200mm 이상\n"
        "- NFSC 103: 스프링클러 헤드 간격 기준\n"
        "- KCS 31 20 05: 배관 경사도 최소 1/100\n"
    )


# =========================================================
# 2. CAD 엔티티 정보 조회 Tool (도메인 공통)
# =========================================================
@tool
def get_cad_entity_info_tool(handle: str, drawing_data: str = "{}") -> str:
    """
    CAD 도면에서 특정 handle 의 엔티티 정보를 조회합니다.

    Args:
        handle       : 조회할 CAD 객체의 handle 값
        drawing_data : 도면 데이터 JSON 문자열
                       {"entities": [{handle, type, layer, ...}, ...]}

    Returns:
        엔티티 정보 JSON 문자열 (없으면 오류 메시지)
    """
    try:
        data: dict = json.loads(drawing_data) if isinstance(drawing_data, str) else drawing_data
    except (json.JSONDecodeError, TypeError):
        return json.dumps({"error": "drawing_data 파싱 실패"}, ensure_ascii=False)

    entities: list = data.get("entities") or data.get("elements") or []
    for ent in entities:
        if str(ent.get("handle", "")) == str(handle):
            return json.dumps(ent, ensure_ascii=False, indent=2)

    return json.dumps({"error": f"handle={handle!r} 엔티티를 찾을 수 없습니다."}, ensure_ascii=False)


# =========================================================
# 3. 다중객체 매핑 모호성 해소 Tool (도메인 공통)
#    ← multi_object_mapper.py 의 LLM fallback 을 tool 로 감싼 버전
#       에이전트가 자율적으로 호출할 수 있도록 @tool 형태로 제공
# =========================================================
@tool
def resolve_ambiguous_mapping_tool(
    text_entity_json: str,
    candidate_a_json: str,
    candidate_b_json: str,
    domain_hint: str = "",
) -> str:
    """
    두 후보 객체(candidate_a, candidate_b) 중 어느 쪽이 텍스트 엔티티와
    올바르게 매핑되는지 판단합니다.

    점수 차이가 작아 자동 매핑을 확신할 수 없을 때 호출하세요.

    Args:
        text_entity_json  : 텍스트 엔티티 JSON ({"handle":..., "text":..., ...})
        candidate_a_json  : 후보 A 엔티티 JSON
        candidate_b_json  : 후보 B 엔티티 JSON
        domain_hint       : 도메인 설명 (예: "배관", "건축") — 프롬프트 보강용

    Returns:
        선택된 후보의 handle 문자열
    """
    import asyncio

    from backend.services.agents.common.multi_object_mapper import llm_fallback_resolver

    try:
        text_entity = json.loads(text_entity_json)
        candidate_a = json.loads(candidate_a_json)
        candidate_b = json.loads(candidate_b_json)
    except (json.JSONDecodeError, TypeError) as exc:
        return f"ERROR: JSON 파싱 실패 — {exc}"

    # @tool 은 동기 함수이므로 비동기 resolver 를 이벤트 루프로 실행
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                future = pool.submit(
                    asyncio.run,
                    llm_fallback_resolver(text_entity, candidate_a, candidate_b, domain_hint),
                )
                return future.result()
        else:
            return loop.run_until_complete(
                llm_fallback_resolver(text_entity, candidate_a, candidate_b, domain_hint)
            )
    except Exception as exc:  # noqa: BLE001
        logger.error("[resolve_ambiguous_mapping_tool] LLM fallback 실패: %s", exc)
        return candidate_a.get("handle", "UNKNOWN")


# =========================================================
# 편의 목록 — 도메인에서 그대로 import 해서 쓸 수 있게
# =========================================================
COMMON_TOOLS = [
    search_law_tool,
    get_cad_entity_info_tool,
    resolve_ambiguous_mapping_tool,
]
