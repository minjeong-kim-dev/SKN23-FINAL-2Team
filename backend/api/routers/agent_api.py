"""
File    : backend/api/routers/agent_api.py
Author  : 양창일
Create  : 2026-04-07
Description : 도메인별 agent 실행 요청을 받는 API 라우터

Modification History :
    - 2026-04-07 (양창일) : 초기 구조 생성
    - 2026-04-08 (양창일) : 응답 스키마 및 고정 도메인 검증 적용
"""

from fastapi import APIRouter, HTTPException

from backend.api.schemas.agent import AgentExecuteRequest, AgentExecuteResponse
from backend.services.agent_service import AgentService

router = APIRouter()
agent_service = AgentService()


@router.post("/agent/execute", response_model=AgentExecuteResponse)
async def execute_agent(body: AgentExecuteRequest):
    try:
        result = await agent_service.run(body.domain, body.payload)
        return AgentExecuteResponse(
            status="success",
            message=f"{body.domain} agent route ready",
            data=result,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
