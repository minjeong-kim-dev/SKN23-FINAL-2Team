"""
File : backend/services/rag_service.py
Author : 송주엽
Create : 2026-04-03
Description : pgvector 기반 RAG 파이프라인 (DB-03, DB-05)

담당 : 송주엽
WBS : DB-03 (2026-04-16 ~ 04-20), DB-05 (2026-04-17 ~ 04-21)
"""

from sqlalchemy.ext.asyncio import AsyncSession
from backend.core.config import settings


class RagService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def search(self, query: str, domain: str, top_k: int = 5) -> list[str]:
        """
        쿼리를 임베딩하여 pgvector에서 유사 규정 청크를 검색한다.

        TODO(송주엽):
          1. OpenAI Embeddings API로 query 임베딩 생성
          2. pgvector <=> 연산자로 cosine similarity 검색
          3. domain 필터 적용 (전기/배관/건축/소방)
          4. top_k 결과 content 반환
        """
        # 임시 stub — 빈 컨텍스트 반환
        return []

    async def embed(self, text: str) -> list[float]:
        """
        텍스트를 임베딩 벡터로 변환한다.
        TODO(송주엽): OpenAI text-embedding-3-small 또는 BGE 모델 사용
        """
        raise NotImplementedError("embed() — TODO(송주엽)")
