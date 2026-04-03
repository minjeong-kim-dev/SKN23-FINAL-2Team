"""
File    : backend/services/retriever.py
Author  : 송주엽
WBS     : DB-02, DB-03, DB-05
Create  : 2026-04-03
Description :
    pgvector(영구 법규 DB)와 FAISS/Redis(세션 단위 시방서 DB)를 통합하는 리트리버.
    에이전트가 규정을 검색할 때 반드시 이 파일을 통해 조회한다.

    검색 우선순위 (DOC-05):
        1순위: 세션 단위 시방서 (파란색 구름 마크 → 상단 배치)
        2순위: 영구 법규 DB (pgvector cosine similarity)

    컬렉션 분리 전략 (DB-05):
        - kec          : 한국전기설비규정 (전기 에이전트)
        - building     : 건축법 (건축 에이전트)
        - nfsc         : 소방법/NFPA (소방 에이전트)
        - wps          : WPS/ASME 배관 규정 (배관 에이전트)
        - spec_{id}    : 세션별 시방서 (In-Memory, FAISS)

TODO(송주엽):
    - pgvector cosine similarity 쿼리 구현 (DB-03)
    - 도메인 → 컬렉션명 매핑 완성 (DB-05)
    - FAISS 세션 저장소 구현 (DOC-02)
    - 임베딩 모델 결정: nomic-embed-text 또는 bge-m3 (DB-05)
"""

from sqlalchemy.ext.asyncio import AsyncSession
from typing import Any


DOMAIN_TO_COLLECTION = {
    "전기": "kec",
    "건축": "building",
    "소방": "nfsc",
    "배관": "wps",
}


class Retriever:
    def __init__(self, db: AsyncSession):
        self.db = db
        self._session_stores: dict[str, Any] = {}   # session_id → FAISS 인스턴스

    async def search(
        self,
        query: str,
        domain: str,
        session_id: str | None = None,
        top_k: int = 5,
    ) -> list[dict]:
        """
        통합 검색. 시방서 결과를 법규 결과보다 앞에 배치한다.

        Returns:
            [{"content": str, "source": str, "score": float, "type": "spec"|"law"}]
        """
        results = []

        # 1순위: 세션 시방서 검색 (In-Memory FAISS)
        if session_id and session_id in self._session_stores:
            spec_results = await self._search_session_spec(query, session_id, top_k=3)
            results.extend(spec_results)

        # 2순위: pgvector 법규 검색
        law_results = await self._search_pgvector(query, domain, top_k=top_k)
        results.extend(law_results)

        return results[:top_k]

    async def add_session_spec(self, session_id: str, chunks: list[str]) -> int:
        """
        세션 단위 시방서 청크를 FAISS In-Memory에 저장한다 (DOC-02).
        TODO(송주엽): FAISS 인덱스 생성 및 임베딩 저장 구현
        """
        # stub
        return 0

    def remove_session_spec(self, session_id: str) -> None:
        """세션 종료 시 시방서 데이터 즉시 파기 (DOC-06)"""
        self._session_stores.pop(session_id, None)

    async def _search_pgvector(self, query: str, domain: str, top_k: int) -> list[dict]:
        """
        pgvector에서 cosine similarity로 관련 법규 청크를 검색한다.
        TODO(송주엽): 쿼리 임베딩 생성 후 <=> 연산자로 조회 구현
        """
        return []

    async def _search_session_spec(self, query: str, session_id: str, top_k: int) -> list[dict]:
        """
        FAISS 세션 저장소에서 시방서 청크를 검색한다.
        TODO(송주엽): FAISS similarity_search 구현
        """
        return []
