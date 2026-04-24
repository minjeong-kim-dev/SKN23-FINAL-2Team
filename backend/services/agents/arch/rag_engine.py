"""
File    : backend/services/agents/architecture/rag_engine.py
Author  : 김다빈
WBS     : AI-05 (건축 도메인 에이전트)
Create  : 2026-04-15

Description :
    건축 도메인 전용 멀티-쿼리 RAG 엔진.

    검색 파이프라인:
        1. 서브쿼리 구성
           - 메인 쿼리 + 건축 도메인 고정 서브쿼리 (ARCH_SUB_QUERIES, 10개)

        2. 병렬 하이브리드 검색 (asyncio.gather)
           - 각 서브쿼리 → Dense + Sparse → RRF 후보 추출
           - 영구 시방서(document_chunks) + 임시 시방서(temp_document_chunks)

        3. 후보 취합 + 중복 제거
           - 청크 id(PK) 기준 dedup
           - 모든 서브쿼리 결과를 하나의 후보 풀로 합침

        4. Reranker 1회 적용
           - 메인 쿼리 기준 Cross-Encoder 재정렬
           - 최종 final_limit개 반환

Usage:
    engine = ArchRagEngine(db)
    results = await engine.retrieve(
        main_query="방화구획 면적 기준",
        final_limit=8,
    )
    # results: list[dict] — content, source, domain, doc_name, section_id 포함
"""

import asyncio
import logging
from typing import Any

from sqlalchemy.orm import Session

from backend.services import vector_service
from backend.models.schema import DocumentChunk, TempDocumentChunk

log = logging.getLogger(__name__)

# 서브쿼리당 RRF 후보 수 (많을수록 recall↑, DB 부하↑)
_CANDIDATE_PER_QUERY = 10
# Reranker 최대 입력 후보 수
_MAX_RERANK_POOL = 120

# DB에 저장된 건축 도메인 값 (document_chunks.domain 컬럼 기준)
_ARCH_DB_DOMAINS = ["건축", "건축 시방서"]

# ── 건축 도메인 고정 서브쿼리 ────────────────────────────────────────────────
# 단일 쿼리로 놓치기 쉬운 건축법 법규 카테고리를 보완합니다.
ARCH_SUB_QUERIES: list[str] = [
    # 방화·피난
    "방화구획 면적 3000제곱미터 이하 설치 기준 건축법 시행령",
    "방화문 갑종 을종 차열 차연 성능 기준",
    "내화구조 방화벽 방화구획 관통부 처리 기준",

    # 피난 동선
    "직통계단 피난계단 특별피난계단 설치 기준 폭 단높이 단너비",
    "복도 통로 최소 폭 피난 경로 기준",
    "피난 보행거리 출구 간격 수평 이동 거리 기준",

    # 채광·환기·면적
    "거실 채광창 환기창 면적 바닥면적 비율 건축법",
    "최소 실 면적 거실 침실 주거 기준",
    "층고 반자높이 최솟값 거실 복도 계단실",

    # 접근성
    "장애인 편의시설 경사로 접근로 위생시설 설치 기준",
]


class ArchRagEngine:
    """
    건축 도메인 전용 멀티-쿼리 RAG 엔진.

    Parameters
    ----------
    db : SQLAlchemy Session
    """

    def __init__(self, db: Session):
        self.db = db

    async def retrieve(
        self,
        main_query: str,
        document_id: str | None = None,
        spec_guid: str | None = None,
        org_id: str | None = None,
        extra_queries: list[str] | None = None,
        candidate_limit: int = _CANDIDATE_PER_QUERY,
        final_limit: int = 8,
    ) -> list[dict]:
        """
        멀티-쿼리 하이브리드 검색 → 취합 → Reranker 파이프라인 실행.

        Parameters
        ----------
        main_query     : 사용자/에이전트 원본 쿼리
        document_id    : 영구 시방서 특정 문서 ID (None = arch 전체)
        spec_guid      : 임시 시방서 문서 ID
        org_id         : 임시 시방서 조직 ID
        extra_queries  : 호출자가 추가하는 동적 서브쿼리
        candidate_limit: 서브쿼리당 RRF 후보 수
        final_limit    : Reranker 최종 반환 수

        Returns
        -------
        list[dict] — 각 항목: {source, document_id, content, domain,
                               category, doc_name, section_id, chunk_index}
        """
        # ── 1. 서브쿼리 구성 ───────────────────────────────────────────────
        queries = self._build_queries(main_query, extra_queries)
        log.info(
            "[ArchRagEngine] queries=%d개, final_limit=%d",
            len(queries), final_limit,
        )

        # ── 2. 병렬 검색 ──────────────────────────────────────────────────
        tasks = [
            self._search_one(q, document_id, spec_guid, org_id, candidate_limit)
            for q in queries
        ]
        results_per_query: list[list] = await asyncio.gather(*tasks)

        # ── 3. 취합 + 중복 제거 ────────────────────────────────────────────
        pool = self._merge(results_per_query)
        log.info(
            "[ArchRagEngine] 취합 후 후보 %d개 (dedup 전 합계: %d개)",
            len(pool),
            sum(len(r) for r in results_per_query),
        )

        if len(pool) > _MAX_RERANK_POOL:
            pool = pool[:_MAX_RERANK_POOL]

        # ── 4. Reranker (메인 쿼리 기준 1회) ─────────────────────────────
        reranked = await vector_service.rerank_chunks(main_query, pool, limit=final_limit)
        log.info("[ArchRagEngine] Reranker 완료, 최종 %d개 반환", len(reranked))

        return [self._to_dict(chunk) for chunk in reranked]

    # ── 내부 메서드 ─────────────────────────────────────────────────────────

    def _build_queries(
        self,
        main_query: str,
        extra_queries: list[str] | None,
    ) -> list[str]:
        """메인 쿼리 + 건축 고정 서브쿼리 + 동적 추가 쿼리 합성."""
        all_queries = [main_query] + ARCH_SUB_QUERIES + (extra_queries or [])
        seen: set[str] = set()
        unique = []
        for q in all_queries:
            if q not in seen:
                seen.add(q)
                unique.append(q)
        return unique

    async def _search_one(
        self,
        query: str,
        document_id: str | None,
        spec_guid: str | None,
        org_id: str | None,
        limit: int,
    ) -> list:
        """단일 쿼리 → 영구 + 임시 하이브리드 검색 (Reranker 없이 RRF까지).

        영구 시방서는 _ARCH_DB_DOMAINS(건축, 건축 시방서)를 병렬 검색합니다.
        """
        tasks_inner = [
            vector_service.hybrid_search_permanent_chunks(
                self.db, query,
                document_id=document_id,
                domain=domain,
                limit=limit,
            )
            for domain in _ARCH_DB_DOMAINS
        ]
        if spec_guid and org_id:
            tasks_inner.append(
                vector_service.hybrid_search_temp_chunks(
                    self.db, query,
                    spec_guid=spec_guid,
                    org_id=org_id,
                    limit=limit,
                )
            )

        results = await asyncio.gather(*tasks_inner, return_exceptions=True)
        chunks: list = []
        for r in results:
            if isinstance(r, Exception):
                log.warning("[ArchRagEngine] 서브쿼리 검색 오류 (건너뜀): %s", r)
            else:
                chunks.extend(r)
        return chunks

    @staticmethod
    def _merge(results_per_query: list[list]) -> list:
        """
        여러 서브쿼리 결과를 하나의 후보 풀로 합치고 중복을 제거합니다.
        청크 DB id(PK)를 키로 사용하며, 먼저 등장한 순서를 유지합니다.
        (앞쪽 = 메인 쿼리에 가까우므로 우선순위 높음)
        """
        seen: set[int] = set()
        merged: list = []
        for chunks in results_per_query:
            for chunk in chunks:
                pk = getattr(chunk, "id", None)
                if pk is None or pk not in seen:
                    if pk is not None:
                        seen.add(pk)
                    merged.append(chunk)
        return merged

    @staticmethod
    def _to_dict(chunk) -> dict[str, Any]:
        """DB 모델(DocumentChunk | TempDocumentChunk) → 에이전트 소비용 dict 변환."""
        is_temp = isinstance(chunk, TempDocumentChunk)
        return {
            "source":      "temp" if is_temp else "permanent",
            "document_id": (
                chunk.temp_document_id if is_temp else chunk.document_id
            ),
            "chunk_index": chunk.chunk_index,
            "content":     chunk.content,
            "domain":      chunk.domain,
            "category":    chunk.category,
            "doc_name":    chunk.doc_name,
            "section_id":  chunk.section_id,
        }
