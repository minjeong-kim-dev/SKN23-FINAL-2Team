"""
File    : backend/services/agents/fire/sub/query.py
Author  : 김민정
Create  : 2026-04-15
Description : 소방 법규 및 기준을 위한 하이브리드 RAG 검색 에이전트.

Modification History:
    - 2026-04-15 (김민정) : 하이브리드 RAG 기반 법규 검색 로직 구현
    - 2026-04-18 (김지우) : llm_service 연동으로 리팩터링
    - 2026-04-19 (김민정) : 누락된 임포트 추가 및 하이브리드 RAG 런타임 오류 수정
    - 2026-04-23       : piping 방식과 동일하게 통일 (AsyncSession, vector_service 기반)
    - 2026-05-04       : QueryRagEngine 도입 — 멀티쿼리·domain 확장·reranker 적용
"""

<<<<<<< Updated upstream
import json
import logging

from sqlalchemy.ext.asyncio import AsyncSession
from backend.services.llm_service import generate_answer
from backend.services.agents.fire.rag_engine import FireRagEngine

=======
import logging
import re
from functools import lru_cache
from sqlalchemy import select, text
from backend.core.database import SessionLocal
from backend.models.schema import DocumentChunk, MappingRule, StandardTerm
from backend.services.vector_service import get_embedding, rerank_chunks

@tool
async def call_query_agent(query: str) -> str:
    """
    국가화재안전기준(NFSC) 및 소방 시방서 데이터를 RAG를 통해 조회합니다.
    설계 기준, 설치 간격, 법적 근거 등 소방 관련 지식이 필요할 때 사용합니다.
    조회할 규정이나 기준 관련 질문을 입력으로 받습니다.
    """
    import json
    # 툴 실행 시 내부적으로 QueryAgent를 생성하여 로직 수행
    with SessionLocal() as db:
        agent = QueryAgent(db)
        results = await agent.execute(query)
    
    return json.dumps(results, ensure_ascii=False)
>>>>>>> Stashed changes

class QueryAgent:
    FIRE_DOMAINS = ("fire", "소방")
    FINAL_LIMIT = 8

<<<<<<< Updated upstream
    def __init__(self, db: AsyncSession):
        self.db  = db
        self._rag = FireRagEngine(db)

    @staticmethod
    def _normalize_limit(limit, default: int = FINAL_LIMIT) -> int:
        try:
            value = int(limit)
            return max(1, min(value, 50))
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _fire_extra_queries(query: str) -> list[str]:
        q = (query or "").lower()
        extra: list[str] = []

        def add_if(triggers: tuple[str, ...], anchors: list[str]) -> None:
            if any(t.lower() in q for t in triggers):
                extra.extend(anchors)

        add_if(
            ("스프링클러", "sprinkler", "헤드", "살수", "방수구역", "간격"),
            ["스프링클러 헤드 설치 간격 살수반경 NFSC", "스프링클러 설비 배관 헤드 수량 배치 기준"],
        )
        add_if(
            ("감지기", "detector", "화재감지", "연기", "열감지"),
            ["감지기 설치 높이 감지 면적 설치 간격 NFSC", "자동화재탐지설비 감지기 기준"],
        )
        add_if(
            ("소화전", "hydrant", "옥내소화전", "방수압", "방수량"),
            ["옥내소화전 설치 기준 방수압력 방수량 이격거리 NFSC"],
        )
        add_if(
            ("소화기", "extinguisher", "보행거리", "능력단위"),
            ["소화기 설치 기준 보행거리 능력단위 소방시설법"],
        )
        add_if(
            ("펌프", "pump", "가압송수", "토출", "양정"),
            ["소방펌프 토출압력 양정 유량 기준 NFSC"],
        )
        add_if(
            ("배관", "밸브", "플랜지", "관경", "구경", "압력배관"),
            ["소방 배관 재질 구경 밸브 플랜지 KS KCS NFSC"],
        )
        add_if(
            ("방화문", "방화구획", "내화", "제연", "연기"),
            ["방화문 방화구획 제연설비 소방시설법 건축법 NFSC"],
        )

        extra.extend(["NFSC", "소방시설법 시행령 시행규칙", "화재안전기술기준 KCS KS"])
        seen: set[str] = set()
        deduped: list[str] = []
        for item in extra:
            if item and item not in seen:
                seen.add(item)
                deduped.append(item)
        return deduped[:6]

    async def execute(
        self,
        query: str,
        spec_guid: str | None = None,
        org_id: str | None = None,
        domain: str = "fire",
        limit: int = 5,
        permanent_category: str | None = None,
        target_doc: str | None = None,
        strict_target_doc: bool = False,
        **kwargs,
    ) -> list[dict]:
        """
        소방 법규(NFSC) / 시방서를 FireRagEngine으로 검색합니다.

        공개 API는 기존과 동일. 내부에서 멀티쿼리·domain 확장·reranker를 적용합니다.
        결과가 없으면 빈 리스트를 반환하며, 상위 레이어에서 안내 메시지를 출력합니다.
        """
        query = (query or "").strip()
        if not query:
            logging.warning("[FireQueryAgent] 빈 query 입력")
            return []

        limit = self._normalize_limit(limit)
        logging.info(
            "[FireQueryAgent] query=%r domain=%s limit=%s target_doc=%r strict=%s category=%r ignored_kwargs=%s",
            query[:120],
            domain,
            limit,
            target_doc,
            strict_target_doc,
            permanent_category,
            sorted(kwargs.keys()) if kwargs else [],
        )

        return await self._rag.retrieve(
            main_query         = query,
            spec_guid          = spec_guid,
            org_id             = org_id,
            domain             = domain,
            extra_queries      = self._fire_extra_queries(query),
            final_limit        = max(limit, self.FINAL_LIMIT),
            include_default_queries = False,
            permanent_category = permanent_category,
            target_doc         = target_doc,
            strict_target_doc  = strict_target_doc,
        )
=======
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
>>>>>>> Stashed changes

    async def resolve_terms(self, terms: list) -> dict:
        """
        도면의 레이어/블록명(terms)을 받아 표준 소방 타입으로 매핑합니다.
        """
<<<<<<< Updated upstream
        if not terms:
=======
        from backend.services import llm_service
        if not terms or not self.llm_client:
>>>>>>> Stashed changes
            return {}

        search_query = f"소방 도면 기호 및 용어 정의: {', '.join(terms[:10])}"
        knowledge_data = await self.execute(search_query)
        knowledge_context = "\n".join([r["content"] for r in knowledge_data if r.get("content")])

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

<<<<<<< Updated upstream
=======
        response = await llm_service.generate_answer(   
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            response_format={"type": "json_object"}
        )

>>>>>>> Stashed changes
        try:
            response_data = await generate_answer(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                response_format={"type": "json_object"}
            )
            return response_data.get("mapping", {})
        except Exception as e:
            logging.warning("[FireQueryAgent] 용어 매핑 오류: %s", e)
            return {}
