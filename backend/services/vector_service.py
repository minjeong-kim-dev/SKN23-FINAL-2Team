"""
File    : backend/services/vector_service.py
Author  : 김지우
Date    : 2026-04-14
Description : 임시 및 영구 시방서 테이블 검색 로직 (Dense + Sparse 하이브리드 RAG)
"""
import asyncio
import json
import torch
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from FlagEmbedding import BGEM3FlagModel
from backend.models.schema import TempDocumentChunk, DocumentChunk


# ──────────────────────────────────────────────
# 임베딩 모델 초기화 (Dense + Sparse 통합)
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
    device=_device,
)


async def get_embedding(text: str) -> list[float]:
    """Dense 임베딩 반환 (1024차원) — 모델 추론을 별도 스레드에서 실행"""
    def _encode() -> list[float]:
        result = embedding_model.encode(
            [text],
            return_dense=True,
            return_sparse=False,
            return_colbert_vecs=False,
        )
        return result["dense_vecs"][0].tolist()

    return await asyncio.to_thread(_encode)


async def get_sparse_embedding(text: str) -> dict[str, float]:
    """Sparse 임베딩 반환 (token_id → weight dict, JSONB 저장 포맷) — 별도 스레드에서 실행"""
    def _encode() -> dict[str, float]:
        result = embedding_model.encode(
            [text],
            return_dense=False,
            return_sparse=True,
            return_colbert_vecs=False,
        )
        lexical = result["lexical_weights"][0]
        return {str(k): float(v) for k, v in lexical.items()}

    return await asyncio.to_thread(_encode)


# ──────────────────────────────────────────────
# Dense 검색
# ──────────────────────────────────────────────

def search_temp_chunks(
    db: Session, query_vector: list, spec_guid: str, org_id: str, limit: int = 5
) -> list[TempDocumentChunk]:
    query = (
        select(TempDocumentChunk)
        .where(TempDocumentChunk.org_id == org_id)
        .where(TempDocumentChunk.temp_document_id == spec_guid)
        .order_by(TempDocumentChunk.dense_embedding.cosine_distance(query_vector))
        .limit(limit)
    )
    return db.execute(query).scalars().all()


def search_permanent_chunks(
    db: Session,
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
    return db.execute(q).scalars().all()


# ──────────────────────────────────────────────
# Sparse 검색 (JSONB 내적 기반)
# ──────────────────────────────────────────────

def _sparse_score_subquery() -> str:
    """쿼리 sparse 벡터와 저장된 JSONB sparse 벡터의 내적(dot product) SQL 조각"""
    return """(
        SELECT COALESCE(
            SUM((q.val::float) * COALESCE((c.sparse_embedding ->> q.key)::float, 0)),
            0
        )
        FROM jsonb_each_text(:sparse_json::jsonb) AS q(key, val)
    )"""


def search_temp_chunks_sparse(
    db: Session,
    sparse_vec: dict[str, float],
    spec_guid: str,
    org_id: str,
    limit: int = 5,
) -> list[TempDocumentChunk]:
    """Sparse 임베딩 내적 기반 임시 청크 검색"""
    sparse_json = json.dumps(sparse_vec)
    stmt = text(f"""
        SELECT c.id,
               {_sparse_score_subquery().replace('c.sparse_embedding', 'c.sparse_embedding')} AS sparse_score
        FROM temp_document_chunks c
        WHERE c.org_id = :org_id
          AND c.temp_document_id = :spec_guid
          AND c.sparse_embedding IS NOT NULL
        ORDER BY sparse_score DESC
        LIMIT :limit
    """)
    rows = db.execute(
        stmt,
        {"sparse_json": sparse_json, "org_id": org_id, "spec_guid": spec_guid, "limit": limit},
    ).fetchall()

    if not rows:
        return []

    ids = [r[0] for r in rows]
    id_rank = {id_: rank for rank, id_ in enumerate(ids)}
    chunks = db.execute(
        select(TempDocumentChunk).where(TempDocumentChunk.id.in_(ids))
    ).scalars().all()
    return sorted(chunks, key=lambda c: id_rank.get(c.id, 9999))


def search_permanent_chunks_sparse(
    db: Session,
    sparse_vec: dict[str, float],
    document_id: str | None = None,
    domain: str | None = None,
    limit: int = 5,
) -> list[DocumentChunk]:
    """Sparse 임베딩 내적 기반 영구 청크 검색"""
    sparse_json = json.dumps(sparse_vec)

    where_clauses = ["c.sparse_embedding IS NOT NULL"]
    params: dict = {"sparse_json": sparse_json, "limit": limit}

    if document_id:
        where_clauses.append("c.document_id = :document_id")
        params["document_id"] = document_id
    if domain:
        where_clauses.append("c.domain = :domain")
        params["domain"] = domain

    where_sql = " AND ".join(where_clauses)
    stmt = text(f"""
        SELECT c.id,
               (
                   SELECT COALESCE(
                       SUM((q.val::float) * COALESCE((c.sparse_embedding ->> q.key)::float, 0)),
                       0
                   )
                   FROM jsonb_each_text(:sparse_json::jsonb) AS q(key, val)
               ) AS sparse_score
        FROM document_chunks c
        WHERE {where_sql}
        ORDER BY sparse_score DESC
        LIMIT :limit
    """)
    rows = db.execute(stmt, params).fetchall()

    if not rows:
        return []

    ids = [r[0] for r in rows]
    id_rank = {id_: rank for rank, id_ in enumerate(ids)}
    chunks = db.execute(
        select(DocumentChunk).where(DocumentChunk.id.in_(ids))
    ).scalars().all()
    return sorted(chunks, key=lambda c: id_rank.get(c.id, 9999))


# ──────────────────────────────────────────────
# Hybrid RAG (Dense + Sparse → RRF 융합)
# ──────────────────────────────────────────────

def _rrf_merge(
    dense_results: list,
    sparse_results: list,
    k: int = 60,
    limit: int = 5,
) -> list:
    """Reciprocal Rank Fusion으로 Dense/Sparse 결과를 병합합니다."""
    scores: dict[int, dict] = {}

    for rank, chunk in enumerate(dense_results):
        scores.setdefault(chunk.id, {"chunk": chunk, "score": 0.0})
        scores[chunk.id]["score"] += 1.0 / (k + rank + 1)

    for rank, chunk in enumerate(sparse_results):
        scores.setdefault(chunk.id, {"chunk": chunk, "score": 0.0})
        scores[chunk.id]["score"] += 1.0 / (k + rank + 1)

    sorted_items = sorted(scores.values(), key=lambda x: x["score"], reverse=True)
    return [item["chunk"] for item in sorted_items[:limit]]


async def hybrid_search_temp_chunks(
    db: Session,
    query: str,
    spec_guid: str,
    org_id: str,
    limit: int = 5,
) -> list[TempDocumentChunk]:
    """Dense + Sparse RRF 하이브리드 임시 시방서 검색 (임베딩 병렬 생성)"""
    dense_vec, sparse_vec = await asyncio.gather(
        get_embedding(query),
        get_sparse_embedding(query),
    )

    dense_results = search_temp_chunks(db, dense_vec, spec_guid, org_id, limit=limit * 2)
    sparse_results = search_temp_chunks_sparse(db, sparse_vec, spec_guid, org_id, limit=limit * 2)

    return _rrf_merge(dense_results, sparse_results, limit=limit)


async def hybrid_search_permanent_chunks(
    db: Session,
    query: str,
    document_id: str | None = None,
    domain: str | None = None,
    limit: int = 5,
) -> list[DocumentChunk]:
    """Dense + Sparse RRF 하이브리드 영구 시방서 검색 (임베딩 병렬 생성)"""
    dense_vec, sparse_vec = await asyncio.gather(
        get_embedding(query),
        get_sparse_embedding(query),
    )

    dense_results = search_permanent_chunks(db, dense_vec, document_id=document_id, domain=domain, limit=limit * 2)
    sparse_results = search_permanent_chunks_sparse(db, sparse_vec, document_id=document_id, domain=domain, limit=limit * 2)

    return _rrf_merge(dense_results, sparse_results, limit=limit)
