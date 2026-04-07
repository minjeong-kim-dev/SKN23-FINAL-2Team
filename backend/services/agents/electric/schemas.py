"""
File    : backend/agents/schemas.py
Author  : 김지우
Create  : 2026-04-07
Description : 서브 에이전트(매핑, 검색, 수정, 도면, 법률) 호출을 위한 OpenAI Tool 스키마 정의

Modification History :
    - 2026-04-06 (김지우) : 초기 에이전트 인터페이스 설계
    - 2026-04-07 (김지우) : 5개 서브 에이전트별 상세 파라미터 규격화
"""

ELECTRIC_SUB_AGENT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "call_mapping_agent",
            "description": "도면 내 설비 좌표와 전력망 토폴로지를 매핑하고 부하 상태를 동기화합니다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "layout_data": {"type": "string", "description": "JSON 형태의 도면 배치 데이터"}
                },
                "required": ["layout_data"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "call_search_agent",
            "description": "AWS RDS에서 시방서 및 설비 스펙 데이터를 하이브리드 RAG로 검색합니다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "검색할 규정이나 스펙 쿼리"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "call_law_agent",
            "description": "배치된 설비가 KEC 전기설비규정 등 법적 시방서를 준수하는지 검증합니다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_id": {"type": "string", "description": "검증 대상 설비 고유 ID"}
                },
                "required": ["target_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "call_modification_agent",
            "description": "규정 위반 시 설비 재배치 좌표 계산 및 전력 제어 대안을 생성합니다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "violation_context": {"type": "string", "description": "위반 내용 및 현재 환경 정보"}
                },
                "required": ["violation_context"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "call_drawing_agent",
            "description": "C# 클라이언트로 최종 제어 명령을 전송하거나 도면 상태를 업데이트합니다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "실행할 CAD/VR 제어 명령 JSON"}
                },
                "required": ["command"]
            }
        }
    }
]