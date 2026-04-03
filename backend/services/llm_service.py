"""
File : backend/services/llm_service.py
Author : 양창일
Create : 2026-04-03
Description : LLM 호출 클라이언트 (OpenAI-compatible API)
              RunPod vLLM (Qwen3 72B) 또는 GPT-4o 공용 인터페이스

담당 : 양창일 (INF-05, INF-10)
"""

from openai import AsyncOpenAI
from backend.core.config import settings
from typing import Any


class LLMService:
    def __init__(self):
        self._client = AsyncOpenAI(
            api_key=settings.LLM_API_KEY,
            base_url=settings.LLM_BASE_URL,
        )

    async def chat(
        self,
        system: str,
        user: str,
        cad_data: dict[str, Any] | None = None,
    ) -> str:
        """
        LLM에 메시지를 전송하고 텍스트 응답을 반환한다.
        cad_data가 있으면 user 메시지에 JSON으로 첨부한다.
        """
        user_content = user
        if cad_data:
            import json
            user_content += f"\n\n[CAD 데이터]\n```json\n{json.dumps(cad_data, ensure_ascii=False, indent=2)}\n```"

        response = await self._client.chat.completions.create(
            model=settings.LLM_MODEL,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user_content},
            ],
            temperature=0.1,
        )
        return response.choices[0].message.content or ""
