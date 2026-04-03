"""
File    : backend/api/routes/health.py
Author  : 김민정
WBS     : API-05
Create  : 2026-04-03
Description :
    서버 상태 확인 API. C# 플러그인 시작 시 자동으로 호출하여
    서버 연결 여부와 LLM 모델 로드 상태를 확인한다.

    GET /api/v1/health
        응답: 서버 상태 / vLLM 모델 로드 여부 / GPU·VRAM 사용량
        서버 미응답 시: C# 플러그인에서 '서버 연결 실패' 안내 표시

TODO(김민정):
    - vLLM 엔드포인트 /models 호출로 모델 로드 여부 확인
    - GPU/VRAM 사용량: nvidia-smi 또는 pynvml로 조회
    - 응답 지연 시 timeout 처리 (3초 제한)
"""

from fastapi import APIRouter
from pydantic import BaseModel
import httpx
from backend.core.config import settings

router = APIRouter()


class HealthResponse(BaseModel):
    status: str                       # "ok" | "degraded" | "error"
    llm_loaded: bool
    llm_model: str
    gpu_vram_used_gb: float | None
    gpu_vram_total_gb: float | None


@router.get("/health", response_model=HealthResponse)
async def health_check():
    """
    서버 전체 상태를 반환한다.
    LLM 서버(vLLM/OpenAI)에 모델 목록을 요청하여 로드 여부를 확인한다.
    """
    llm_loaded = False
    gpu_used = None
    gpu_total = None

    # vLLM 모델 로드 확인
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{settings.LLM_BASE_URL}/models",
                                    headers={"Authorization": f"Bearer {settings.LLM_API_KEY}"})
            llm_loaded = resp.status_code == 200
    except Exception:
        llm_loaded = False

    # TODO(김민정): pynvml로 GPU VRAM 사용량 조회
    # import pynvml
    # pynvml.nvmlInit()
    # handle = pynvml.nvmlDeviceGetHandleByIndex(0)
    # info = pynvml.nvmlDeviceGetMemoryInfo(handle)
    # gpu_used = info.used / 1e9
    # gpu_total = info.total / 1e9

    return HealthResponse(
        status="ok" if llm_loaded else "degraded",
        llm_loaded=llm_loaded,
        llm_model=settings.LLM_MODEL,
        gpu_vram_used_gb=gpu_used,
        gpu_vram_total_gb=gpu_total,
    )
