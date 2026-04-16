"""
File    : backend/services/agents/fire/sub/query.py
Author  : 김민정
Create  : 2026-04-15
Description : 소방 법규 및 기준을 위한 하이브리드 RAG 검색 에이전트. 용어 해석 기능을 포함합니다.

Modification History:
    - 2026-04-15 (김민정) : 하이브리드 RAG 기반 법규 검색 로직 구현
"""

import json
from langchain.tools import tool
from backend.core.database import SessionLocal
from backend.services.vector_service import hybrid_search_permanent_chunks

@tool
async def call_query_agent(query: str) -> str:
    """
    국가화재안전기준(NFSC) 및 소방 시방서 데이터를 RAG를 통해 조회합니다.
    설계 기준, 설치 간격, 법적 근거 등 소방 관련 지식이 필요할 때 사용합니다.
    조회할 규정이나 기준 관련 질문을 입력으로 받습니다.
    """
    # 툴 실행 시 내부적으로 QueryAgent를 생성하여 로직 수행
    with SessionLocal() as db:
        agent = QueryAgent(db)
        results = await agent.execute(query)
    
    return json.dumps(results, ensure_ascii=False)

class QueryAgent:
    def __init__(self, db, llm_client=None):
        self.db = db
        self.llm_client = llm_client
        self.model = "qwen3.5-27b-qlora"
        self.doc_id = "NFSC_FIRE_SAFETY"

    async def execute(self, query: str) -> list:
        """
        Dense + Sparse RRF 하이브리드 검색합니다.
        """
        results = await hybrid_search_permanent_chunks(
            self.db, 
            query, 
            document_id=self.doc_id, 
            domain="fire",
            limit=5
        )
        
        return [
            {
                "source": getattr(c, "source", "NFSC"), 
                "article": getattr(c, "article", ""),
                "content": getattr(c, "content", "")
            } for c in results
        ]

    async def resolve_terms(self, terms: list) -> dict:
        """
        도면의 레이어/블록명(terms)을 받아 표준 소방 타입으로 매핑합니다.
        이 함수는 FireAgent에서 지능형 매핑을 위해 내부적으로 호출합니다.
        """
        if not terms or not self.llm_client:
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

        response = self.llm_client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            response_format={"type": "json_object"}
        )

        try:
            result = json.loads(response.choices[0].message.content)
            return result.get("mapping", {})
        except:
            return {}