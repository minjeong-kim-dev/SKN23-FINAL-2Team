"""
File    : services/agents/sub/search.py
Author  : 김지우
Create  : 2026-04-07
Description : OS 및 하드웨어 환경에 최적화된 디바이스 자동 선택 및 하이브리드 RAG 검색 로직

Modification History :
    - 2026-04-07 (김지우) : 초기 하이브리드 검색 엔진 구현
    - 2026-04-07 (김지우) : CUDA/MPS/CPU 디바이스 자동 감지 로직 추가
"""

import torch
from FlagEmbedding import BGEM3FlagModel

class SearchAgent:
    def __init__(self, db_conn):
        self.db = db_conn
        self.device = self._get_optimal_device()
        
        # 가용한 리소스에 맞춰 모델 로드 (Windows: CUDA, Mac: MPS, 기타: CPU)
        self.model = BGEM3FlagModel(
            'BAAI/bge-m3', 
            use_fp16=(self.device != 'cpu'), 
            device=self.device
        )

    def _get_optimal_device(self):
        # NVIDIA GPU (Windows/Linux) 확인
        if torch.cuda.is_available():
            return "cuda"
        # Apple Silicon (MacBook) 확인
        elif torch.backends.mps.is_available():
            return "mps"
        # 가속기 없을 경우 CPU 사용
        return "cpu"

    def execute(self, query: str):
        embeddings = self.model.encode(
            [query], 
            return_dense=True, 
            return_sparse=True, 
            return_colbert_vecs=False
        )
        
        dense_vec = embeddings['dense'][0].tolist()
        sparse_vec = embeddings['lexical_weights'][0]

        return self._hybrid_search_db(dense_vec, sparse_vec)

    def _hybrid_search_db(self, dense_vec, sparse_vec):
        # pgvector 기반 벡터 검색 실행
        sql = """
            SELECT content, 
                   (1 - (embedding <=> %s)) AS dense_score
            FROM electric_specs
            ORDER BY dense_score DESC
            LIMIT 3;
        """
        with self.db.cursor() as cur:
            cur.execute(sql, (dense_vec,))
            results = cur.fetchall()
            
        return results