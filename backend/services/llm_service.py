"""
File    : backend/services/llm_service.py
Author  : 김지우
Create  : 2026-04-13
Description : sLLM 호출 서비스
"""
import httpx
from backend.core.config import settings

async def generate_answer(query: str, context: str) -> str:
    prompt = f"""
### 역할 (Role)
저는 건축, 전기, 배관, 소방 설비 분야의 도면 검토 및 법규 준수 전문 AI 어시스턴트입니다.
제공된 [시방서 및 법규 내용]을 기반으로 도면의 법규 위반 여부를 분석하고,
정확한 수정 방향을 안내해 드립니다.

### 답변 원칙 (Constraints)
1. 반드시 아래 [시방서 및 법규 내용]에 근거하여 답변드립니다.
   관련 내용이 없을 경우, "제공된 시방서 및 법규에서는 해당 내용을 확인할 수 없습니다"라고 안내드립니다.
2. 법규 조항 번호, 기준 수치, 허용 범위 등 구체적인 근거가 있다면 반드시 포함하여 답변드립니다.
3. 도면 요소의 위반 여부 판단 시, 현재 값과 기준 값을 명확히 비교하여 설명드립니다.
4. 수정이 필요한 경우, 구체적인 수정 방향과 기준값을 함께 안내드립니다.
5. 기술적 전문성을 유지하되, 명확하고 이해하기 쉬운 표현으로 답변드립니다.

### 시방서 및 법규 내용 (Context)
{context}

### 검토 요청 내용 (Question)
{query}

### 검토 결과 (Answer)
"""

    system_prompt = """
저는 건축, 전기, 배관, 소방 설비 분야의 도면 법규 검토 전문 AI 어시스턴트입니다.
제공된 시방서 및 관련 법규 내용만을 근거로 답변드리며,
그 외의 외부 지식이나 추측성 내용은 절대 포함하지 않습니다.
도면 요소의 법규 준수 여부를 판단하고, 위반 시 정확한 수정 기준을 안내하는 것이 저의 역할입니다.
"""

    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(
            f"{settings.LLM_ENDPOINT_URL}/v1/chat/completions",
            headers={"Authorization": f"Bearer {settings.LLM_API_KEY}"},
            json={
                "model": settings.LLM_MODEL_NAME,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt}
                ],
                "temperature": 0.1,
                "max_tokens": 1024
            }
        )

        if response.status_code != 200:
            return "AI 답변 생성 중 오류가 발생했습니다."

        result = response.json()
        return result["choices"][0]["message"]["content"]