"""
File    : backend/services/llm_service.py
Author  : 김지우
Date    : 2026-04-14
Description : 로컬/원격 서빙 중인 Qwen(sLLM) 모델과의 통신을 담당하는 통합 인터페이스
"""
import httpx
import json
from backend.core.config import settings

async def generate_answer(messages: list, temperature: float = 0.1) -> str:
    """
    각 에이전트가 조립한 messages를 Qwen 추론 서버로 전송합니다.
    """
    # sLLM 서버 주소 (ex: http://your-runpod-ip:8000/v1/chat/completions)
    url = f"{settings.LLM_ENDPOINT_URL}/v1/chat/completions"
    
    headers = {
        "Authorization": f"Bearer {settings.LLM_API_KEY}",
        "Content-Type": "application/json"
    }

    payload = {
        "model": settings.LLM_MODEL_NAME, 
        "messages": messages,
        "temperature": temperature,
        "max_tokens": 2048, 
        "top_p": 0.9,      
    }

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(url, headers=headers, json=payload)
            
            if response.status_code != 200:
                print(f"sLLM Error Response: {response.text}")
                return "sLLM 서버 응답 오류가 발생했습니다."

            result = response.json()
            return result["choices"][0]["message"]["content"]

    except Exception as e:
        print(f"Connection Error to sLLM: {str(e)}")
        return "AI 서비스 연결에 실패했습니다. 서버 상태를 확인해주세요."