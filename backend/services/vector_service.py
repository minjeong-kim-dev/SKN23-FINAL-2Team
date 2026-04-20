"""
File    : backend/services/vector_service.py
Author  : 김지우
Date    : 2026-04-14
Description : 임시 및 영구 시방서 테이블 검색 로직 (Dense + Sparse 하이브리드 RAG)

Modification History :
    - 2026-04-14 (김지우) : Dense + Sparse RRF 하이브리드 검색 초기 구현
    - 2026-04-15 (김다빈) : BGE Reranker 추가 — RRF 이후 Cross-Encoder 재정렬 단계 도입
                           hybrid_search_*_with_rerank() 함수 추가 (기존 함수 호환 유지)
    - 2026-04-17 (김지우) : _sparse_score_subquery함수에 대해 상수 관리로 변경 (가독성 위함))
    - 2026-04-18 (김지우) : local_files_only=True 추가 (모델 로컬 저장소 사용)
"""
import os
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1" 

import asyncio
import logging
import torch
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, text
# from sqlalchemy.orm import Session (제거함)
from FlagEmbedding import BGEM3FlagModel, FlagReranker
from backend.models.schema import TempDocumentChunk, DocumentChunk

# ──────────────────────────────────────────────
# 임베딩 / 리랭커 모델 초기화
# ──────────────────────────────────────────────
def _get_optimal_device() -> str:
    if torch.cuda.is_available():
        return "cuda"
    elif torch.backends.mps.is_available():
        return "mps"
    return "cpu"

_device = _get_optimal_device()

embedding_model = BGEM3FlagModel(
    "BAAI/bge-m3",
    use_fp16=(_device != "cpu"),
    device=_device
)

_reranker_model = FlagReranker(
    "BAAI/bge-reranker-v2-m3",
    use_fp16=(_device != "cpu"),
    device=_device
)

# ──────────────────────────────────────────────
# Dense 임베딩 생성 (Sparse 기능 제거)
# ──────────────────────────────────────────────

async def get_embedding(text: str) -> list[float]:
    """Dense 임베딩 반환 (1024차원)"""
    def _encode() -> list[float]:
        result = embedding_model.encode(
            [text],
            return_dense=True,
            return_sparse=False,
            return_colbert_vecs=False,
        )
        return result["dense_vecs"][0].tolist()

    return await asyncio.to_thread(_encode)


# ──────────────────────────────────────────────
# Dense 검색
# ──────────────────────────────────────────────

async def search_temp_chunks(
    db: AsyncSession, query_vector: list, spec_guid: str, org_id: str, limit: int = 5
) -> list[TempDocumentChunk]:
    query = (
        select(TempDocumentChunk)
        .where(TempDocumentChunk.org_id == org_id)
        .where(TempDocumentChunk.temp_document_id == spec_guid)
        .order_by(TempDocumentChunk.dense_embedding.cosine_distance(query_vector))
        .limit(limit)
    )
    result = await db.execute(query)
    return result.scalars().all()


async def search_permanent_chunks(
    db: AsyncSession,
    query_vector: list,
    document_id: str | None = None,
    domain: str | None = None,
    limit: int = 5,
) -> list[DocumentChunk]:
    q = select(DocumentChunk)
    if document_id:
        q = q.where(DocumentChunk.document_id == document_id)
    if domain:
        q = q.where(DocumentChunk.domain == domain)
    q = q.order_by(DocumentChunk.dense_embedding.cosine_distance(query_vector)).limit(limit)
    result = await db.execute(q)
    return result.scalars().all()


# ──────────────────────────────────────────────
# Lexical 검색 (tsvector + pg_trgm 하이브리드)
# ──────────────────────────────────────────────

async def search_temp_chunks_lexical(
    db: AsyncSession,
    query: str,
    spec_guid: str,
    org_id: str,
    limit: int = 5,
) -> list[TempDocumentChunk]:
    """tsvector(키워드) 및 pg_trgm(오타/유사도) 기반 임시 청크 검색"""
    stmt = text("""
        SELECT c.id,
               (ts_rank_cd(c.search_vector, websearch_to_tsquery('simple', :query)) +
                COALESCE(similarity(c.section_id, :query), 0)) AS lexical_score
        FROM temp_document_chunks c
        WHERE c.org_id = :org_id
          AND c.temp_document_id = :spec_guid
          AND (c.search_vector @@ websearch_to_tsquery('simple', :query) OR c.section_id % :query)
        ORDER BY lexical_score DESC
        LIMIT :limit
    """)
    result = await db.execute(
        stmt,
        {"query": query, "org_id": org_id, "spec_guid": spec_guid, "limit": limit},
    )
    rows = result.fetchall()

    if not rows:
        return []

    ids = [r[0] for r in rows]
    id_rank = {id_: rank for rank, id_ in enumerate(ids)}
    result_chunks = await db.execute(
        select(TempDocumentChunk).where(TempDocumentChunk.id.in_(ids))
    )
    chunks = result_chunks.scalars().all()
    return sorted(chunks, key=lambda c: id_rank.get(c.id, 9999))


async def search_permanent_chunks_lexical(
    db: AsyncSession,
    query: str,
    document_id: str | None = None,
    domain: str | None = None,
    limit: int = 5,
) -> list[DocumentChunk]:
    """tsvector(키워드) 및 pg_trgm(오타/유사도) 기반 영구 청크 검색"""
    where_clauses = ["(c.search_vector @@ websearch_to_tsquery('simple', :query) OR c.section_id % :query)"]
    params: dict = {"query": query, "limit": limit}

    if document_id:
        where_clauses.append("c.document_id = :document_id")
        params["document_id"] = document_id
    if domain:
        where_clauses.append("c.domain = :domain")
        params["domain"] = domain

    where_sql = " AND ".join(where_clauses)
    stmt = text(f"""
        SELECT c.id,
               (ts_rank_cd(c.search_vector, websearch_to_tsquery('simple', :query)) +
                COALESCE(similarity(c.section_id, :query), 0)) AS lexical_score
        FROM document_chunks c
        WHERE {where_sql}
        ORDER BY lexical_score DESC
        LIMIT :limit
    """)
    result = await db.execute(stmt, params)
    rows = result.fetchall()

    if not rows:
        return []

    ids = [r[0] for r in rows]
    id_rank = {id_: rank for rank, id_ in enumerate(ids)}
    result_chunks = await db.execute(
        select(DocumentChunk).where(DocumentChunk.id.in_(ids))
    )
    chunks = result_chunks.scalars().all()
    return sorted(chunks, key=lambda c: id_rank.get(c.id, 9999))


# ──────────────────────────────────────────────
# Hybrid RAG (Dense + Lexical → RRF 융합)
# ──────────────────────────────────────────────

def _rrf_merge(
    dense_results: list,
    lexical_results: list,
    k: int = 60,
    limit: int = 5,
) -> list:
    scores: dict[int, dict] = {}

    for rank, chunk in enumerate(dense_results):
        scores.setdefault(chunk.id, {"chunk": chunk, "score": 0.0})
        scores[chunk.id]["score"] += 1.0 / (k + rank + 1)

    for rank, chunk in enumerate(lexical_results):
        scores.setdefault(chunk.id, {"chunk": chunk, "score": 0.0})
        scores[chunk.id]["score"] += 1.0 / (k + rank + 1)

    sorted_items = sorted(scores.values(), key=lambda x: x["score"], reverse=True)
    return [item["chunk"] for item in sorted_items[:limit]]


async def hybrid_search_temp_chunks(
    db: AsyncSession,
    query: str,
    spec_guid: str,
    org_id: str,
    limit: int = 5,
) -> list[TempDocumentChunk]:
    dense_vec = await get_embedding(query)

    # Dense 검색과 Lexical(SQL) 검색을 분리하여 실행
    dense_results   = await search_temp_chunks(db, dense_vec, spec_guid, org_id, limit=limit * 2)
    lexical_results = await search_temp_chunks_lexical(db, query, spec_guid, org_id, limit=limit * 2)

    return _rrf_merge(dense_results, lexical_results, limit=limit)


async def hybrid_search_permanent_chunks(
    db: AsyncSession,
    query: str,
    document_id: str | None = None,
    domain: str | None = None,
    limit: int = 5,
) -> list[DocumentChunk]:
    dense_vec = await get_embedding(query)

    dense_results   = await search_permanent_chunks(db, dense_vec, document_id=document_id, domain=domain, limit=limit * 2)
    lexical_results = await search_permanent_chunks_lexical(db, query, document_id=document_id, domain=domain, limit=limit * 2)

    return _rrf_merge(dense_results, lexical_results, limit=limit)


# ──────────────────────────────────────────────
# Reranker (Cross-Encoder 재정렬)
# ──────────────────────────────────────────────

async def rerank_chunks(query: str, chunks: list, limit: int) -> list:
    return await _rerank(query, chunks, limit)

async def _rerank(query: str, chunks: list, limit: int) -> list:
    if not chunks:
        return chunks

    pairs = [[query, chunk.content] for chunk in chunks]

    def _score() -> list[float]:
        return _reranker_model.compute_score(pairs, normalize=True)

    try:
        scores = await asyncio.to_thread(_score)
    except Exception as e:
        logging.warning("[vector_service] reranker 오류, RRF 순서 유지: %s", e)
        return chunks[:limit]

    ranked = sorted(zip(scores, chunks), key=lambda x: x[0], reverse=True)
    return [chunk for _, chunk in ranked[:limit]]


async def hybrid_search_permanent_chunks_with_rerank(
    db: AsyncSession,
    query: str,
    document_id: str | None = None,
    domain: str | None = None,
    rrf_limit: int = 20,
    final_limit: int = 5,
) -> list[DocumentChunk]:
    dense_vec = await get_embedding(query)

    dense_results   = await search_permanent_chunks(db, dense_vec, document_id=document_id, domain=domain, limit=rrf_limit * 2)
    lexical_results = await search_permanent_chunks_lexical(db, query, document_id=document_id, domain=domain, limit=rrf_limit * 2)

    rrf_results = _rrf_merge(dense_results, lexical_results, limit=rrf_limit)
    return await _rerank(query, rrf_results, limit=final_limit)


async def hybrid_search_temp_chunks_with_rerank(
    db: AsyncSession,
    query: str,
    spec_guid: str,
    org_id: str,
    rrf_limit: int = 20,
    final_limit: int = 5,
) -> list[TempDocumentChunk]:
    dense_vec = await get_embedding(query)

    dense_results   = await search_temp_chunks(db, dense_vec, spec_guid, org_id, limit=rrf_limit * 2)
    lexical_results = await search_temp_chunks_lexical(db, query, spec_guid, org_id, limit=rrf_limit * 2)

    rrf_results = _rrf_merge(dense_results, lexical_results, limit=rrf_limit)
    return await _rerank(query, rrf_results, limit=final_limit)


async def get_dictionary_chunks(db: AsyncSession, domain: str) -> list[DocumentChunk]:
    query = (
        select(DocumentChunk)
        .filter(
            DocumentChunk.domain    == domain,
            DocumentChunk.category  == "dictionary",
        )
        .order_by(DocumentChunk.section_id)
    )
    result = await db.execute(query)
    return result.scalars().all()