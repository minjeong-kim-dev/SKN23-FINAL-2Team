"""
File    : backend/services/agents/piping/sub/query.py
Author  : 송주엽
Create  : 2026-04-09
Description : OS 및 하드웨어 환경에 최적화된 디바이스 자동 선택 및 배관 시방서 하이브리드 RAG 검색

Modification History :
    - 2026-04-09 (송주엽) : 하이브리드 RAG 검색(Query) 질의 로직 작성
"""

import torch
from FlagEmbedding import BGEM3FlagModel


class QueryAgent:
    def __init__(self, db_conn):
        self.db = db_conn
        self.device = self._get_optimal_device()
        self.model = BGEM3FlagModel(
            "BAAI/bge-m3",
            use_fp16=(self.device != "cpu"),
            device=self.device,
        )

    def _get_optimal_device(self) -> str:
        if torch.cuda.is_available():
            return "cuda"
        elif torch.backends.mps.is_available():
            return "mps"
        return "cpu"

    def execute(self, query: str) -> list:
        embeddings = self.model.encode(
            [query],
            return_dense=True,
            return_sparse=True,
            return_colbert_vecs=False,
        )
        dense_vec = embeddings["dense"][0].tolist()
        sparse_vec = embeddings["lexical_weights"][0]
        return self._hybrid_search_db(dense_vec, sparse_vec)

    def _hybrid_search_db(self, dense_vec: list, sparse_vec) -> list:
        sql = """
            SELECT content,
                   (1 - (embedding <=> %s)) AS dense_score
            FROM piping_specs
            ORDER BY dense_score DESC
            LIMIT 3;
        """
        with self.db.cursor() as cur:
            cur.execute(sql, (dense_vec,))
            results = cur.fetchall()
        return results
