"""
File    : backend/api/routers/search_api.py
Author  : 김지우
Create  : 2026-04-13
Description : 사이드카에서 읽어온 spec_guid를 이용하여 DB에서 유사한 청크를 검색하고,
              sLLM을 통해 사용자 질문에 대한 최종 답변을 생성 및 채팅 기록을 저장하는 API 라우터

Modification History :
    - 2026-04-13 (김지우) : 초기 구조 생성
    - 2026-04-13 (김지우) : 예외 처리 보강 및 llm_service 연동을 통한 RAG 파이프라인 완성
    - 2026-04-13 (김지우) : 일반 DB를 활용한 채팅 세션 저장 로직 추가
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from backend.core.database import get_db

from backend.models.schema import ChatMessage
from backend.services import vector_service, llm_service

router = APIRouter()

@router.get("/search/spec")
async def search_specification(
    query: str,
    spec_guid: str,
    org_id: str,
    db: Session = Depends(get_db)
):
    """
    단순 벡터 검색 API (LLM 없이 검색된 원문 컨텍스트만 반환)
    """
    try:
        query_vector = await vector_service.get_embedding(query)
        
        chunks = vector_service.search_temp_chunks(
            db=db, 
            query_vector=query_vector, 
            spec_guid=spec_guid, 
            org_id=org_id
        )
        
        if not chunks:
            return {"message": "관련 내용을 찾을 수 없습니다.", "context": ""}
            
        context = "\n\n".join([c.content for c in chunks])
        
        return {
            "status": "success",
            "context": context,
            "source_count": len(chunks)
        }
        
    except Exception as e:
        print(f"Search API Error: {str(e)}")
        raise HTTPException(status_code=500, detail="검색 처리 중 오류가 발생했습니다.")


@router.post("/chat/spec")
async def chat_with_spec(
    session_id: str,
    query: str,
    spec_guid: str,
    org_id: str,
    db: Session = Depends(get_db)
):
    """
    RAG 통합 API (채팅 기록 저장 -> 로컬 벡터 검색 -> sLLM 답변 생성 -> 답변 저장)
    """
    try:
        # 1. 사용자 질문을 일반 DB에 저장
        user_msg = ChatMessage(session_id=session_id, role="user", content=query)
        db.add(user_msg)
        db.commit()
        
        # 2. 로컬 임베딩 모델을 통한 질문 벡터화 (빠른 처리)
        query_vector = await vector_service.get_embedding(query)
        
        # 3. pgvector 유사도 검색
        chunks = vector_service.search_temp_chunks(
            db=db, 
            query_vector=query_vector, 
            spec_guid=spec_guid, 
            org_id=org_id
        )
        
        # 4. 컨텍스트 병합 및 LLM 답변 생성
        if not chunks:
            answer = "해당 시방서에서는 관련 내용을 찾을 수 없습니다."
            unique_sources = []
        else:
            context_text = "\n\n".join([c.content for c in chunks])
            answer = await llm_service.generate_answer(query, context_text)
            unique_sources = list(set([c.doc_name for c in chunks if c.doc_name]))
        
        # 5. 생성된 AI 답변을 일반 DB에 저장
        ai_msg = ChatMessage(session_id=session_id, role="assistant", content=answer)
        db.add(ai_msg)
        db.commit()
        
        return {
            "status": "success",
            "answer": answer,
            "sources": unique_sources
        }
        
    except Exception as e:
        # DB 트랜잭션 도중 에러 발생 시 롤백 처리
        db.rollback()
        print(f"Chat API Error: {str(e)}")
        raise HTTPException(status_code=500, detail="AI 답변 생성 중 오류가 발생했습니다.")