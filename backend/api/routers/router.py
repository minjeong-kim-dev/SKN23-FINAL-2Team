from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from services.agent_service import AgentService

api_router = APIRouter()
agent_service = AgentService()

# C#에서 서버로 보낼 데이터 규격
class ChatRequest(BaseModel):
    domain: str
    payload: dict

@api_router.post("/agent")
async def process_agent_request(request: ChatRequest):
    try:
        # 서비스 객체에 도메인과 데이터 전달
        result = await agent_service.run(request.domain, request.payload)
        return {"status": "success", "data": result}
        
    except ValueError as e:
        # 도메인이 잘못 들어왔을 경우의 에러 처리
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        # 그 외 서버 에러 처리
        raise HTTPException(status_code=500, detail="서버 에러가 발생했습니다.")