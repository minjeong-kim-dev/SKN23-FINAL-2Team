"""
File    : services/agents/electric/sub/search.py
Author  : 김지우
Create  : 2026-04-07
Description : 전기 도메인 하이브리드 RAG 검색 (Dense + Sparse RRF)

Modification History :
    - 2026-04-07 (김지우) : 초기 하이브리드 검색 엔진 구현
    - 2026-04-07 (김지우) : CUDA/MPS/CPU 디바이스 자동 감지 로직 추가
    - 2026-04-19 (송주엽) : vector_service 기반으로 리팩터링 (전기/KEC/KECG/KECS 도메인 병합)
"""

from sqlalchemy.ext.asyncio import AsyncSession
from backend.services import vector_service


class SearchAgent:
    # DB에 저장된 전기 관련 도메인 값 목록
    ELECTRIC_DOMAINS = ("전기", "KEC", "KECG", "KECS")

    def __init__(self, db: AsyncSession):
        self.db = db

    async def execute(self, query: str, limit: int = 5) -> list[dict]:
        """
        전기 도메인 하이브리드 검색 (전기, KEC, KECG, KECS 도메인 병합).
        """
        chunks_all = []
        for domain in self.ELECTRIC_DOMAINS:
            results = await vector_service.hybrid_search_permanent_chunks(
                self.db,
                query,
                domain=domain,
                limit=limit,
            )
            chunks_all.extend(results)

        # 중복 제거 (document_id + chunk_index 기준)
        seen: set = set()
        deduped = []
        for c in chunks_all:
            key = (getattr(c, "document_id", None), getattr(c, "chunk_index", None))
            if key not in seen:
                seen.add(key)
                deduped.append(c)

        return [
            {
                "source": "permanent",
                "document_id": getattr(c, "document_id", ""),
                "chunk_index": getattr(c, "chunk_index", 0),
                "content": getattr(c, "content", ""),
                "domain": getattr(c, "domain", ""),
                "category": getattr(c, "category", ""),
                "doc_name": getattr(c, "doc_name", ""),
                "section_id": getattr(c, "section_id", ""),
            }
            for c in deduped[:limit]
        ]
