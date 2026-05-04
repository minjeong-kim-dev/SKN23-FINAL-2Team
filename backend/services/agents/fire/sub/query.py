"""
File    : backend/services/agents/fire/sub/query.py
Author  : 김민정
Create  : 2026-04-15
Description : 소방 법규 및 기준을 위한 하이브리드 RAG 검색 에이전트.

Modification History:
    - 2026-04-15 (김민정) : 하이브리드 RAG 기반 법규 검색 로직 구현
    - 2026-04-18 (김지우) : llm_service 연동으로 리팩터링
    - 2026-04-19 (김민정) : 누락된 임포트 추가 및 하이브리드 RAG 런타임 오류 수정
    - 2026-04-23       : piping 방식과 동일하게 통일 (AsyncSession, vector_service 기반)
    - 2026-05-04       : QueryRagEngine 도입 — 멀티쿼리·domain 확장·reranker 적용
"""

import json
import logging

from sqlalchemy.ext.asyncio import AsyncSession
from backend.services.llm_service import generate_answer
from backend.services.agents.fire.query_rag_engine import QueryRagEngine


class QueryAgent:
    FIRE_DOMAINS = ("fire", "소방")  # 정보성 — 실제 검색은 QueryRagEngine이 담당

    def __init__(self, db: AsyncSession):
        self.db  = db
        self._rag = QueryRagEngine(db)

    async def execute(
        self,
        query: str,
        spec_guid: str | None = None,
        org_id: str | None = None,
        domain: str = "fire",
        limit: int = 5,
        permanent_category: str | None = None,
    ) -> list[dict]:
        """
        소방 법규(NFSC) / 시방서를 QueryRagEngine으로 검색합니다.

        공개 API는 기존과 동일. 내부에서 멀티쿼리·domain 확장·reranker를 적용합니다.
        결과가 없으면 빈 리스트를 반환하며, 상위 레이어에서 안내 메시지를 출력합니다.
        """
        return await self._rag.retrieve(
            main_query         = query,
            spec_guid          = spec_guid,
            org_id             = org_id,
            domain             = domain,
            final_limit        = max(limit, 6),
            permanent_category = permanent_category,
        )

    async def resolve_terms(self, terms: list) -> dict:
        """
        도면의 레이어/블록명(terms)을 받아 표준 소방 타입으로 매핑합니다.
        """
        if not terms:
            return {}

        search_query = f"소방 도면 기호 및 용어 정의: {', '.join(terms[:10])}"
        knowledge_data = await self.execute(search_query)
        knowledge_context = "\n".join([r["content"] for r in knowledge_data if r.get("content")])

        system_prompt = """
        당신은 소방 설계 도면 해석 전문가입니다.
        [지식 베이스]를 활용하여 [도면 용어 리스트]를 소방 표준 타입으로 매핑하십시오.

        [표준 타입 목록]
        - SPRINKLER_HEAD, FIRE_HYDRANT, FIRE_HYDRANT_BOX, EXTINGUISHER, DETECTOR, ALARM_CONTROL_PANEL, FIRE_WALL, FIRE_DOOR 등

        [출력 스키마]
        { "mapping": { "용어": "표준_타입" } }
        """

        user_prompt = f"""
        [지식 베이스]: {knowledge_context}
        [도면 용어 리스트]: {json.dumps(terms, ensure_ascii=False)}
        """

        try:
            response_data = await generate_answer(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                response_format={"type": "json_object"}
            )
            return response_data.get("mapping", {})
        except Exception as e:
            logging.warning("[FireQueryAgent] 용어 매핑 오류: %s", e)
            return {}
