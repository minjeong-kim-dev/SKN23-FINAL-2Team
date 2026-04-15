"""
File    : backend/services/agents/architecture/sub/query.py
Author  : 김다빈
WBS     : AI-05 (건축 도메인 에이전트)
Create  : 2026-04-15

Description :
    건축법 시방서/법규 검색 에이전트.
    공용 RagEngine을 통해 멀티-쿼리 분기 검색을 수행합니다.

    검색 흐름 (RagEngine 내부):
        메인 쿼리 + 도메인 고정 서브쿼리(arch 10개)
          → 각 쿼리 병렬 하이브리드 검색 (Dense + Sparse → RRF)
          → 후보 취합 + 중복 제거
          → Reranker (BGE-Reranker-v2-m3, 메인 쿼리 기준 1회)
          → 최종 final_limit개 반환

Modification History :
    - 2026-04-15 (김다빈) : 초기 구현 (직접 hybrid_search 호출)
    - 2026-04-15 (김다빈) : RagEngine으로 교체 (멀티-쿼리 + 공용화)
"""

from sqlalchemy.orm import Session

from backend.services.agents.architecture.rag_engine import ArchRagEngine


class QueryAgent:
    FINAL_LIMIT = 8   # Reranker 최종 반환 수

    def __init__(self, db: Session):
        self.db = db
        self._engine = ArchRagEngine(db)

    async def execute(
        self,
        query: str,
        spec_guid: str | None = None,
        org_id: str | None = None,
        domain: str = "arch",
        limit: int | None = None,
    ) -> list[dict]:
        """
        건축법 법규를 멀티-쿼리 하이브리드 검색으로 조회합니다.

        Parameters
        ----------
        query     : 메인 검색 쿼리
        spec_guid : 영구 시방서 특정 문서 ID (None = domain 전체)
        org_id    : 임시 시방서 조직 ID
        domain    : 법규 도메인 (기본 "arch")
        limit     : 최종 반환 개수 (기본값: FINAL_LIMIT=8)

        Returns
        -------
        list[dict] — {source, document_id, content, domain,
                       category, doc_name, section_id, chunk_index}
        """
        return await self._engine.retrieve(
            main_query=query,
            document_id=spec_guid,
            spec_guid=spec_guid,
            org_id=org_id,
            final_limit=limit or self.FINAL_LIMIT,
        )
