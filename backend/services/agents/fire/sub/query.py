"""
File    : backend/services/agents/fire/sub/query.py
Author  : 김민정
Create  : 2026-04-15
Description : 소방 법규 및 기준을 위한 하이브리드 RAG 검색 에이전트. 용어 해석 기능을 포함합니다.

Modification History:
    - 2026-04-15 (김민정) : 하이브리드 RAG 기반 법규 검색 로직 구현
    - 2026-04-18 (김지우) : llm_service 연동으로 리팩터링
    - 2026-04-19 (김민정) : 누락된 임포트 추가 및 하이브리드 RAG 런타임 오류 수정
"""

import json
import logging
import re
from functools import lru_cache
from sqlalchemy import select, text
from langchain.tools import tool
from backend.core.database import SessionLocal
from backend.models.schema import DocumentChunk, MappingRule, StandardTerm
from backend.services.vector_service import get_embedding, rerank_chunks, hybrid_search_permanent_chunks
from backend.services.llm_service import generate_answer  # ✨ 통합 LLM 서비스 임포트

@tool
async def call_query_agent(query: str) -> str:
    """
    국가화재안전기준(NFSC) 및 소방 시방서 데이터를 RAG를 통해 조회합니다.
    설계 기준, 설치 간격, 법적 근거 등 소방 관련 지식이 필요할 때 사용합니다.
    조회할 규정이나 기준 관련 질문을 입력으로 받습니다.
    """
    with SessionLocal() as db:
        agent = QueryAgent(db)
        results = await agent.execute(query)
    
    return json.dumps(results, ensure_ascii=False)

class QueryAgent:
    def __init__(self, db):
        self.db = db
        self.doc_id = "NFSC_FIRE_SAFETY"

    @staticmethod
    @lru_cache(maxsize=100)
    def _fetch_fire_rules_cached() -> dict[str, str]:
        """
        fire 도메인의 매핑 룰을 DB에서 로드하여 캐싱합니다.
        source_key -> standard_name 맵을 반환합니다.
        """
        db = SessionLocal()
        try:
            stmt = (
                select(MappingRule.source_key, StandardTerm.standard_name)
                .join(StandardTerm, MappingRule.standard_term_id == StandardTerm.id)
                .where(MappingRule.domain_type == "fire")
                .where(MappingRule.is_active == True)
            )
            rows = db.execute(stmt).all()
            return {row.source_key: row.standard_name for row in rows}
        except Exception as e:
            logging.warning("[QueryAgent] DB 매핑 로드 실패: %s", e)
            return {}
        finally:
            db.close()

    def generate_ngrams(self, text: str, n: int = 3) -> list[str]:
        """
        입력 텍스트에 대해 n개 문자 단위의 중첩 조각(overlapping n-grams)을 생성합니다.
        예: 'NFSC103' -> ['nfs', 'fsc', 'sc1', 'c10', '103']
        """
        if len(text) < n:
            return [text]
        return [text[i:i+n].lower() for i in range(len(text) - n + 1)]

    def preprocess_query(self, query: str) -> dict:
        """
        1. DB 매핑 적용 (은어 치환)
        2. 조항 번호 패턴(NFSC103 등) 감지 및 N-gram 분할 확장
        """
        rules = self._fetch_fire_rules_cached()
        p_query = query
        
        # 1. 은어/약어 치환
        for slang, standard in rules.items():
            if slang in p_query:
                p_query = p_query.replace(slang, standard)

        # 2. 전문 용어/조항 번호 패턴 감지 및 N-gram 생성
        # 영문+숫자 혼합 형태 또는 대문자 연속 형태 등
        words = p_query.split()
        expanded_keywords = []
        for word in words:
            # 띄어쓰기 없는 조항 번호 의심 패턴 (예: NFSC103, KDS1420)
            if re.match(r'^[A-Za-z]+\d+', word):
                ngrams = self.generate_ngrams(word, 3)
                expanded_keywords.extend(ngrams)
            else:
                expanded_keywords.append(word)
        
        return {
            "processed_query": p_query,
            "expanded_keywords": expanded_keywords
        }

    async def execute(self, query: str) -> list:
        """
        Step 1: 전처리 및 N-gram 확장
        Step 2: 병렬 하이브리드 검색 (Weighted tsvector + Trigram + Dense Vector)
        Step 3: RRF 융합 및 리랭크
        """
        # 1. 전처리
        prepped = self.preprocess_query(query)
        p_query = prepped["processed_query"]
        keywords = prepped["expanded_keywords"]
        
        # 2. 병렬 검색 수행
        dense_vec = await get_embedding(p_query)
        
        # 2-1. 키워드 검색 (Lexical) - tsvector & Trigram
        # 가중치 적용: A(section_id: 1.0), B(doc_name: 0.4), C(content: 0.2)
        ts_query_str = " | ".join([f"'{k}'" for k in keywords if k])
        
        lexical_stmt = text("""
            WITH ts_results AS (
                SELECT id, 
                       ts_rank_cd(search_vector, to_tsquery('simple', :ts_query)) AS rank_score
                FROM document_chunks
                WHERE domain = :domain
                  AND search_vector @@ to_tsquery('simple', :ts_query)
            ),
            trgm_results AS (
                -- 트리그램 유사도 보충 (NFSC103 -> nfs, fsc... 등 파편 일치도 포함)
                SELECT id,
                       MAX(1 - (content <-> k.val)) AS trgm_score
                FROM document_chunks, unnest(string_to_array(:keywords, ',')) AS k(val)
                WHERE domain = :domain
                  AND (content % k.val OR CAST(k.val AS text) % content)
                GROUP BY id
            )
            SELECT t.id, t.rank_score, tr.trgm_score
            FROM ts_results t
            LEFT JOIN trgm_results tr ON t.id = tr.id
            UNION
            SELECT tr.id, 0.0 as rank_score, tr.trgm_score
            FROM trgm_results tr
            WHERE tr.id NOT IN (SELECT id FROM ts_results)
            ORDER BY rank_score DESC, trgm_score DESC
            LIMIT 30
        """)
        
        # 2-2. 의미 검색 (Semantic)
        semantic_stmt = text("""
            SELECT id
            FROM document_chunks
            WHERE domain = :domain
            ORDER BY dense_embedding <=> CAST(:embedding AS vector)
            LIMIT 30
        """)

        # 쿼리 실행
        kw_params = {
            "ts_query": ts_query_str, 
            "domain": "fire", 
            "keywords": ",".join(keywords)
        }
        lexical_rows = self.db.execute(lexical_stmt, kw_params).fetchall()
        semantic_rows = self.db.execute(semantic_stmt, {"domain": "fire", "embedding": dense_vec}).fetchall()

        # 3. RRF (Reciprocal Rank Fusion) 융합
        scores = {}
        k = 60
        
        for rank, row in enumerate(lexical_rows):
            chunk_id = row[0]
            scores[chunk_id] = scores.get(chunk_id, 0) + 1.0 / (k + rank + 1)
            
        for rank, row in enumerate(semantic_rows):
            chunk_id = row[0]
            scores[chunk_id] = scores.get(chunk_id, 0) + 1.0 / (k + rank + 1)
            
        sorted_ids = sorted(scores.keys(), key=lambda x: scores[x], reverse=True)[:15]
        
        if not sorted_ids:
            return []
            
        # 데이터 로드
        chunks = self.db.query(DocumentChunk).filter(DocumentChunk.id.in_(sorted_ids)).all()
        id_to_chunk = {c.id: c for c in chunks}
        results = [id_to_chunk[cid] for cid in sorted_ids if cid in id_to_chunk]
        
        # 4. 리랭크 (Cross-Encoder)
        reranked = await rerank_chunks(p_query, results, limit=5)
        
        return [
            {
                "source": getattr(c, "doc_name", "NFSC"), 
                "article": getattr(c, "section_id", ""),
                "content": getattr(c, "content", "")
            } for c in reranked
        ]

    async def resolve_terms(self, terms: list) -> dict:
        """
        도면의 레이어/블록명(terms)을 받아 표준 소방 타입으로 매핑합니다.
        """
        if not terms:
            return {}

        # 1. 관련 용어 정의를 RAG로 검색
        search_query = f"소방 도면 기호 및 용어 정의: {', '.join(terms[:10])}"
        knowledge_data = await self.execute(search_query)
        knowledge_context = "\n".join([r['content'] for r in knowledge_data])

        # 2. LLM에게 매핑 요청
        system_prompt = """
        당신은 소방 설계 도면 해석 전문가입니다.
        [지식 베이스]를 활용하여 [도면 용어 리스트]를 소방 표준 타입으로 매핑하십시오.

        [표준 타입 목록]
        - SPRINKLER_HEAD, FIRE_HYDRANT, FIRE_HYDRANT_BOX, EXTINGUISHER, DETECTOR, ALARM_CONTROL_PANEL, FIRE_WALL, FIRE_DOOR 등

        [출력 스키마]
        { "mapping": { "용어": "표준_타입" } }
        """

        user_prompt = f"""
        [지식 베이스]: {knowledge_context}
        [도면 용어 리스트]: {json.dumps(terms, ensure_ascii=False)}
        """

        try:
            # ✨ llm_service 사용 및 파싱 간소화
            response_data = await generate_answer(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                response_format={"type": "json_object"}
            )
            return response_data.get("mapping", {})
        except Exception as e:
            print(f"[QueryAgent] 용어 매핑 오류: {str(e)}")
            return {}