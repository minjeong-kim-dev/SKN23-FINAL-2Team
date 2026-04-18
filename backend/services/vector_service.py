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

# 모델 로드 전 최상단에 추가 (HuggingFace 허브 체크를 강제로 끔)
import os
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1" 


import asyncio
import json
import logging
import torch
from sqlalchemy import select, text
from sqlalchemy.orm import Session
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

# Embedding Model 설정
embedding_model = BGEM3FlagModel(
    "BAAI/bge-m3",
    use_fp16=(_device != "cpu"), # CPU가 아닐 때만 fp16 사용 (자동 설정)
    device=_device
)

# Cross-Encoder 리랭커 설정
_reranker_model = FlagReranker(
    "BAAI/bge-reranker-v2-m3",
    use_fp16=(_device != "cpu"), # 중복된 인자 제거
    device=_device
)


# ──────────────────────────────────────────────
# 임베딩 생성
# ──────────────────────────────────────────────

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

def _sparse_score_subquery(table_alias: str = 'c') -> str:
    """쿼리 sparse 벡터와 저장된 JSONB sparse 벡터의 내적(dot product) SQL 조각.
    CAST(:sparse_json AS jsonb) 사용 — SQLAlchemy text()에서 ::jsonb 캐스트는
    파라미터 바인딩(:)과 충돌하므로 CAST() 문법으로 대체.
    """
    return f"""(
        SELECT COALESCE(
            SUM((q.val::float) * COALESCE(({table_alias}.sparse_embedding ->> q.key)::float, 0)),
            0
        )
        FROM jsonb_each_text(CAST(:sparse_json AS jsonb)) AS q(key, val)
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
                   FROM jsonb_each_text(CAST(:sparse_json AS jsonb)) AS q(key, val)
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

    dense_results  = search_temp_chunks(db, dense_vec, spec_guid, org_id, limit=limit * 2)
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

    dense_results  = search_permanent_chunks(db, dense_vec, document_id=document_id, domain=domain, limit=limit * 2)
    sparse_results = search_permanent_chunks_sparse(db, sparse_vec, document_id=document_id, domain=domain, limit=limit * 2)

    return _rrf_merge(dense_results, sparse_results, limit=limit)


# ──────────────────────────────────────────────
# Reranker (Cross-Encoder 재정렬)
# ──────────────────────────────────────────────

async def rerank_chunks(query: str, chunks: list, limit: int) -> list:
    """
    공개 Reranker API.
    RagEngine 등 외부 모듈에서 직접 호출 가능.
    내부 구현은 _rerank()에 위임.
    """
    return await _rerank(query, chunks, limit)


async def _rerank(query: str, chunks: list, limit: int) -> list:
    """
    BGE Reranker v2-m3 Cross-Encoder로 청크를 재정렬합니다.

    Parameters
    ----------
    query  : 사용자 쿼리 원문
    chunks : RRF 결과 청크 리스트 (DocumentChunk | TempDocumentChunk)
    limit  : 최종 반환 개수

    Returns
    -------
    rerank 점수 내림차순으로 정렬된 청크 리스트 (최대 limit개)
    """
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
    db: Session,
    query: str,
    document_id: str | None = None,
    domain: str | None = None,
    rrf_limit: int = 20,
    final_limit: int = 5,
) -> list[DocumentChunk]:
    """
    Dense + Sparse → RRF → Reranker 3단계 영구 시방서 검색.

    Parameters
    ----------
    rrf_limit   : RRF 단계에서 추출할 후보 수 (Reranker 입력 크기)
    final_limit : Reranker 이후 최종 반환 개수
    """
    dense_vec, sparse_vec = await asyncio.gather(
        get_embedding(query),
        get_sparse_embedding(query),
    )

    # 1. Dense + Sparse 각 rrf_limit * 2개씩 검색
    dense_results  = search_permanent_chunks(db, dense_vec, document_id=document_id, domain=domain, limit=rrf_limit * 2)
    sparse_results = search_permanent_chunks_sparse(db, sparse_vec, document_id=document_id, domain=domain, limit=rrf_limit * 2)

    # 2. RRF 융합 (rrf_limit개로 압축)
    rrf_results = _rrf_merge(dense_results, sparse_results, limit=rrf_limit)

    # 3. Cross-Encoder Reranker로 최종 정렬
    return await _rerank(query, rrf_results, limit=final_limit)


async def hybrid_search_temp_chunks_with_rerank(
    db: Session,
    query: str,
    spec_guid: str,
    org_id: str,
    rrf_limit: int = 20,
    final_limit: int = 5,
) -> list[TempDocumentChunk]:
    """
    Dense + Sparse → RRF → Reranker 3단계 임시 시방서 검색.

    Parameters
    ----------
    rrf_limit   : RRF 단계에서 추출할 후보 수
    final_limit : 최종 반환 개수
    """
    dense_vec, sparse_vec = await asyncio.gather(
        get_embedding(query),
        get_sparse_embedding(query),
    )

    dense_results  = search_temp_chunks(db, dense_vec, spec_guid, org_id, limit=rrf_limit * 2)
    sparse_results = search_temp_chunks_sparse(db, sparse_vec, spec_guid, org_id, limit=rrf_limit * 2)

    rrf_results = _rrf_merge(dense_results, sparse_results, limit=rrf_limit)

    return await _rerank(query, rrf_results, limit=final_limit)


def get_dictionary_chunks(db: Session, domain: str) -> list[DocumentChunk]:
    """
    카테고리 'dictionary'로 등록된 사전 청크를 직접 조회합니다.
    임베딩 검색 없이 domain + category 필터로 전체 반환하므로
    항상 사전 내용이 누락 없이 ComplianceAgent에 주입됩니다.

    Parameters
    ----------
    db     : SQLAlchemy Session
    domain : 도메인 코드 ("arch" | "pipe" | "elec" | "fire")

    Returns
    -------
    해당 도메인의 dictionary 청크 목록
    """
    return (
        db.query(DocumentChunk)
        .filter(
            DocumentChunk.domain    == domain,
            DocumentChunk.category  == "dictionary",
        )
        .order_by(DocumentChunk.section_id)
        .all()
    )
