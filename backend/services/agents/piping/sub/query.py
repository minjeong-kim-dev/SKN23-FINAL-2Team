"""
File    : backend/services/agents/piping/sub/query.py
Author  : 송주엽
Date    : 2026-04-14
Description : 배관 시방서 하이브리드 RAG 검색 (Dense + Sparse RRF)
              vector_service의 하이브리드 검색을 통해 임시/영구 시방서를 검색합니다.

Modification History :
    - 2026-04-09 (송주엽) : 초기 작성 (BGEM3FlagModel 직접 사용, raw psycopg2)
    - 2026-04-14 (송주엽) : vector_service 기반으로 리팩터링 (SQLAlchemy Session, RRF Hybrid RAG)
"""

from sqlalchemy.ext.asyncio import AsyncSession
from backend.services import vector_service


class QueryAgent:
    def __init__(self, db: AsyncSession):
        self.db = db

    # document_chunks.domain 값 (S3 standards/pipe/... 와 정합)
    PIPING_DOMAINS = ("pipe",)

    async def execute(
        self,
        query: str,
        spec_guid: str | None = None,
        org_id: str | None = None,
        domain: str = "piping",
        limit: int = 5,
        permanent_category: str | None = None,
    ) -> list[dict]:
        """
        배관 시방서를 하이브리드 RAG(Dense + Sparse RRF)로 검색합니다.

        - 항상 영구 시방서(국가 표준/관리자 업로드)를 먼저 검색
        - spec_guid + org_id 제공 시: 임시 시방서(사용자 업로드)를 추가 검색하여 뒤에 병합
        - 각 소스 내부는 RRF 정렬되나, 두 소스 간 교차 재정렬은 하지 않음 (영구 → 임시 순서)
        """
        results: list[dict] = []

        # 1. 영구 시방서 검색 — document_chunks.domain=pipe (및 선택적 category)
        # spec_guid 는 temp_documents 쪽 ID이므로 영구 청크 검색의 document_id 로 쓰지 않음
        # (AsyncSession은 동시 쿼리 불가 — asyncio.gather 사용 불가)
        search_domains = self.PIPING_DOMAINS if domain in ("piping", "pipe") else (domain,)
        perm_chunks_all = []
        for d in search_domains:
            chunks = await vector_service.hybrid_search_permanent_chunks(
                self.db,
                query,
                document_id=None,
                domain=d,
                category=permanent_category,
                limit=limit,
            )
            perm_chunks_all.extend(chunks)
        # 중복 제거 (chunk_index + document_id 기준) 후 limit 적용
        seen = set()
        perm_chunks = []
        for c in perm_chunks_all:
            key = (c.document_id, c.chunk_index)
            if key not in seen:
                seen.add(key)
                perm_chunks.append(c)
        perm_chunks = perm_chunks[:limit]
        for chunk in perm_chunks:
            results.append({
                "source": "permanent",
                "id": chunk.id,
                "document_id": chunk.document_id,
                "chunk_index": chunk.chunk_index,
                "content": chunk.content,
                "domain": chunk.domain,
                "category": chunk.category,
                "doc_name": chunk.doc_name,
                "section_id": chunk.section_id,
            })

        # 2. 임시 시방서 검색 (사용자 업로드 시방서가 있을 경우)
        if spec_guid and org_id:
            temp_chunks = await vector_service.hybrid_search_temp_chunks(
                self.db,
                query,
                spec_guid=spec_guid,
                org_id=org_id,
                limit=limit,
            )
            for chunk in temp_chunks:
                results.append({
                    "source": "temp",
                    "document_id": chunk.temp_document_id,
                    "chunk_index": chunk.chunk_index,
                    "content": chunk.content,
                    "domain": chunk.domain,
                    "category": chunk.category,
                    "doc_name": chunk.doc_name,
                    "section_id": chunk.section_id,
                })

        return results
