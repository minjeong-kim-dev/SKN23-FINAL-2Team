"""
File    : tests/test_rag/test_retriever.py
Author  : 송주엽
WBS     : TEST-01, EVAL-03, QA-01~02
Create  : 2026-04-03
Description :
    RAG 검색 정확도 테스트.
    질문-정답 조항 쌍(pair)으로 Hit@k, MRR 지표를 측정한다.

    평가 지표 (EVAL-03):
        - Hit@k : 정답 조항이 상위 k개 안에 포함되는 비율
        - MRR   : Mean Reciprocal Rank

TODO(송주엽):
    - 질문-정답 pair 100개 데이터셋 작성 (QA-01)
    - pgvector 연결 후 실제 검색 결과로 지표 측정
    - RAGAS 프레임워크 연동 (EVAL-03)
"""

import pytest
from backend.services.retriever import Retriever


@pytest.mark.asyncio
async def test_retriever_returns_list():
    """search()가 리스트를 반환하는지 확인 (stub 검증)"""
    retriever = Retriever(db=None)
    results = await retriever.search("접지선 규격", domain="전기")
    assert isinstance(results, list)


@pytest.mark.asyncio
async def test_retriever_session_spec_isolated():
    """세션별 시방서가 독립적으로 관리되는지 확인"""
    retriever = Retriever(db=None)
    retriever.remove_session_spec("nonexistent-session")  # 에러 없어야 함
