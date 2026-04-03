"""
File : backend/services/agents/base_agent.py
Author : 양창일
Create : 2026-04-03
Description : 모든 도메인 에이전트의 공통 베이스 클래스

각 에이전트 담당자는 이 클래스를 상속받아 _build_system_prompt()와
_post_process()만 오버라이드하면 된다.
"""

from abc import ABC, abstractmethod
from sqlalchemy.ext.asyncio import AsyncSession
from backend.api.schemas.chat import ChatRequest, ChatResponse
from backend.services.llm_service import LLMService
from backend.services.rag_service import RagService
import uuid


class BaseAgent(ABC):
    def __init__(self, db: AsyncSession):
        self.db = db
        self.llm = LLMService()
        self.rag = RagService(db)

    async def run(self, req: ChatRequest) -> ChatResponse:
        # 1. 관련 규정 검색 (RAG)
        context_chunks = await self.rag.search(
            query=req.message,
            domain=req.agent_type,
            top_k=5,
        )

        # 2. 시스템 프롬프트 구성
        system_prompt = self._build_system_prompt(context_chunks)

        # 3. LLM 호출
        reply = await self.llm.chat(
            system=system_prompt,
            user=req.message,
            cad_data=req.cad_data,
        )

        # 4. 후처리 (위반 파싱 등)
        violations, sources = self._post_process(reply, context_chunks)

        return ChatResponse(
            session_id=req.session_id,
            reply=reply,
            violations=violations,
            sources=sources,
        )

    @abstractmethod
    def _build_system_prompt(self, context_chunks: list[str]) -> str:
        """도메인별 시스템 프롬프트 반환"""

    def _post_process(self, reply: str, context_chunks: list[str]) -> tuple[list, list]:
        """
        응답에서 위반 목록과 출처를 파싱한다.
        기본 구현은 빈 리스트 반환 — 필요 시 오버라이드
        TODO: JSON 파싱 로직 구현
        """
        return [], [c[:80] for c in context_chunks]
