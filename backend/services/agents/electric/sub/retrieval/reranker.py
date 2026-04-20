"""
File    : backend/services/agents/electric/sub/retrieval/reranker.py
Author  : 김지우
Description : 검색된 KEC 및 시방서 문서(Chunk)들의 연관성을 재평가하고 
              노이즈를 제거하여 최적의 문맥(Context)으로 압축하는 리랭커 에이전트.
"""

import logging
from typing import List, Dict, Any
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_openai import ChatOpenAI

from backend.core.config import settings

logger = logging.getLogger(__name__)

class RerankerAgent:
    def __init__(self):
        use_sllm = getattr(settings, "USE_SLLM", False)
        self.llm = ChatOpenAI(
            model=settings.LLM_MODEL_NAME if use_sllm else "gpt-4o-mini",
            temperature=0,
            api_key=settings.LLM_API_KEY if use_sllm else settings.OPENAI_API_KEY,
            base_url=settings.LLM_ENDPOINT_URL if use_sllm else None,
        )
        
        self.system_prompt = """당신은 전기 도면 법규 검토를 위한 '문맥 필터링 에이전트'입니다.
제공된 [도면 설비 목록]과 [검색된 규정]을 대조하여, 해당 규정이 설비 검토에 '실질적으로 필요한지' 판단하십시오.
관련이 있다면 "YES", 없다면 "NO"만 출력하십시오. 설명은 필요 없습니다."""

    async def execute(self, retrieved_docs: List[Dict[str, Any]], mapped_entities: List[Dict[str, Any]], top_k: int = 3) -> List[Dict[str, Any]]:
        """
        검색된 문서를 재정렬하고 필터링하여 최상위 문맥만 반환합니다.
        """
        if not retrieved_docs:
            return []

        # 1. 도면에 존재하는 대상 설비 키워드 추출
        equipment_keywords = self._extract_keywords(mapped_entities)
        
        # 2. 1차 휴리스틱 스코어링 (속도 최적화)
        scored_docs = self._heuristic_scoring(retrieved_docs, equipment_keywords)
        
        # 3. 2차 LLM 정밀 필터링 (상위 후보군 대상)
        # 점수가 높은 순으로 정렬 후 상위 k * 2 개만 LLM으로 검증하여 지연 시간(Latency) 단축
        scored_docs.sort(key=lambda x: x["rerank_score"], reverse=True)
        candidates = scored_docs[:top_k * 2]
        
        final_docs = []
        for doc in candidates:
            # 현장 시방서(CUSTOM_SPEC)는 무조건 통과 (고객사 룰 절대 우위)
            if doc.get("source") == "CUSTOM_SPEC":
                final_docs.append(doc)
                continue
                
            # KEC 일반 법규는 LLM을 통해 도면 설비와의 실질적 연관성 검증
            is_relevant = await self._llm_relevance_check(doc.get("content", ""), equipment_keywords)
            if is_relevant:
                final_docs.append(doc)
                
            if len(final_docs) >= top_k:
                break

        # 최종 선택된 문서들이 없을 경우, 휴리스틱 1위 문서를 Fallback으로 제공
        if not final_docs and candidates:
            final_docs.append(candidates[0])

        return final_docs

    def _extract_keywords(self, mapped_entities: List[Dict[str, Any]]) -> List[str]:
        """도면 데이터에서 설비명(예: 차단기, 분전반, 트레이)을 추출합니다."""
        keywords = set()
        if mapped_entities and isinstance(mapped_entities[0], dict):
            equipments = mapped_entities[0].get("equipments", {})
            for eq in equipments.values():
                name = eq.get("name", "").strip()
                if name: keywords.add(name)
                # 라벨 텍스트도 키워드로 추가
                for label in eq.get("properties", {}).get("labels", []):
                    if isinstance(label, str): keywords.add(label.strip())
        return list(keywords)

    def _heuristic_scoring(self, docs: List[Dict[str, Any]], keywords: List[str]) -> List[Dict[str, Any]]:
        """
        출처 우선순위와 키워드 매칭을 기반으로 기초 점수를 부여합니다.
        """
        scored_docs = []
        for doc in docs:
            score = 1.0
            content = doc.get("content", "")
            
            # [가중치 1] 현장 임시 시방서는 KEC 법규보다 압도적으로 높은 기본 점수 부여
            if doc.get("source") == "CUSTOM_SPEC":
                score += 50.0 
                
            # [가중치 2] 도면에 있는 설비 이름이 문서 내용에 등장할수록 점수 증가
            match_count = sum(1 for kw in keywords if kw.lower() in content.lower())
            score += (match_count * 2.0)
            
            doc_copy = doc.copy()
            doc_copy["rerank_score"] = score
            scored_docs.append(doc_copy)
            
        return scored_docs

    async def _llm_relevance_check(self, content: str, keywords: List[str]) -> bool:
        """LLM을 호출하여 문서 내용이 대상 설비와 관련이 있는지 이진 분류(YES/NO)합니다."""
        if not keywords:
            return True
            
        user_prompt = f"""[도면 설비 목록]: {', '.join(keywords)}
[검색된 규정]: {content}

위 규정이 도면 설비 목록 중 하나라도 배치/검토하는 데 필요한 내용입니까?"""

        try:
            response = await self.llm.ainvoke([
                SystemMessage(content=self.system_prompt),
                HumanMessage(content=user_prompt)
            ])
            answer = response.content.strip().upper()
            return "YES" in answer
        except Exception as e:
            logger.error(f"[Reranker] LLM 필터링 오류: {e}")
            # 에러 발생 시 보수적으로 통과시킴
            return True