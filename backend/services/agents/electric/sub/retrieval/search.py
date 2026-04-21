"""
File    : backend/services/agents/electric/sub/retrieval/search.py
Author  : 김지우
Description : 전기 도메인 하이브리드 RAG 검색 에이전트
              - [공통] 국가 표준 KEC 규정 검색
              - [고객사] org_id 기반 임시 시방서 통합 검색 및 우선순위 부여

Modification History :
    - 2026-04-07 (김지우) : 초기 하이브리드 검색 엔진 구현
    - 2026-04-19 (송주엽) : vector_service 기반으로 리팩터링
    - 2026-04-20 (김지우) : org_id 격리 기반 임시 시방서(CUSTOM_SPEC) 하이브리드 검색 통합
"""

import logging
from sqlalchemy.ext.asyncio import AsyncSession
from backend.services import vector_service

logger = logging.getLogger(__name__)

class SearchAgent:
    # DB에 저장된 전기 관련 공통 도메인
    ELECTRIC_DOMAINS = ("전기", "KEC", "KECG", "KECS")

    def __init__(self, db: AsyncSession):
        self.db = db

    async def execute(self, query: str, org_id: str, spec_guid: str | None = None, limit: int = 5) -> list[dict]:
        """
        전기 도메인 하이브리드 검색 (표준 규정 + 현장 임시 시방서 병합)
        :param org_id: 테넌트 격리를 위한 고객사 고유 ID
        :param spec_guid: 특정 임시 시방서 ID (None이면 org 전체 검색)
        """
        chunks_all = []

        # ====================================================
        # 1. [공통] 국가 표준 KEC 법규 검색 (영구 데이터)
        # ====================================================
        for domain in self.ELECTRIC_DOMAINS:
            try:
                results = await vector_service.hybrid_search_permanent_chunks(
                    self.db,
                    query,
                    domain=domain,
                    limit=limit,
                )
                # 출처 마킹
                for r in results:
                    setattr(r, "source_type", "STANDARD_KEC")
                chunks_all.extend(results)
            except Exception as e:
                logger.warning(f"[SearchAgent] 영구 청크 검색 실패 ({domain}): {e}")

        # ====================================================
        # 2. [고객사 전용] 사용자 업로드 임시 시방서 검색
        # ====================================================
        if org_id:
            try:
                # ✨ 핵심: org_id를 주입하여 타 회사의 시방서가 섞이는 것을 원천 차단 (테넌트 격리)
                temp_results = await vector_service.hybrid_search_temp_chunks(
                    self.db,
                    query,
                    spec_guid=spec_guid,
                    org_id=org_id,
                    limit=limit,
                )
                # 출처 마킹
                for r in temp_results:
                    setattr(r, "source_type", "CUSTOM_SPEC")
                chunks_all.extend(temp_results)
                
            except AttributeError:
                logger.error("[SearchAgent] vector_service에 'hybrid_search_temp_chunks' 메서드 구현이 필요합니다.")
            except Exception as e:
                logger.warning(f"[SearchAgent] 임시 청크 검색 실패: {e}")

        # ====================================================
        # 3. 중복 제거 및 컨텍스트 정렬
        # ====================================================
        seen: set = set()
        deduped = []
        
        # ✨ LLM이 문맥을 읽을 때 '현장 시방서'를 더 중요하게 인지하도록 배열의 앞단으로 정렬 (우선순위 부여)
        chunks_all.sort(key=lambda x: 0 if getattr(x, "source_type", "") == "CUSTOM_SPEC" else 1)

        for c in chunks_all:
            # 임시 시방서 테이블과 영구 테이블의 ID 컬럼명이 다를 수 있음을 대비한 방어 코드
            doc_id = getattr(c, "document_id", getattr(c, "temp_document_id", None))
            chunk_idx = getattr(c, "chunk_index", getattr(c, "chunk_seq", None))
            
            key = (doc_id, chunk_idx)
            if key not in seen and doc_id is not None:
                seen.add(key)
                deduped.append(c)

        # 4. 최종 출력 포맷팅
        return [
            {
                "source": getattr(c, "source_type", "UNKNOWN"),
                "document_id": getattr(c, "document_id", getattr(c, "temp_document_id", "")),
                "chunk_index": getattr(c, "chunk_index", 0),
                "content": getattr(c, "content", ""),
                "domain": getattr(c, "domain", "현장 시방서"),
                "doc_name": getattr(c, "doc_name", getattr(c, "file_name", "사용자 업로드 문서")),
            }
            for c in deduped[:limit * 2]  # 두 소스를 합쳤으므로 넉넉하게 반환
        ]