"""
File    : backend/services/agents/electric/schemas.py
Author  : 김지우
Description : 전기 에이전트 워크플로우의 상태(State) 스키마 및 OpenAI Tool 규격 정의

Modification History :
    - 2026-04-06 (김지우) : 초기 에이전트 인터페이스 설계
    - 2026-04-07 (김지우) : 5개 서브 에이전트별 상세 파라미터 규격화
    - 2026-04-20 (김지우) : LangGraph 기반 워크플로우 상태(State) 모델 및 Phase Enum 통합
"""

from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from datetime import datetime

class WorkflowPhase(str, Enum):
    INIT = "INIT"                               # 초기화
    MAPPED = "MAPPED"                           # 좌표 매핑 완료
    TOPOLOGY_BUILT = "TOPOLOGY_BUILT"           # 연결 구조(위계) 파악 완료
    RETRIEVED = "RETRIEVED"                     # KEC/시방서 검색 완료
    INTERPRETED = "INTERPRETED"                 # 규정 해석 완료 (LLM)
    EVALUATED = "EVALUATED"                     # 규정-도면 수치 비교 완료 (Python)
    PLANNED = "PLANNED"                         # 수정 방향 수립 완료 (LLM)
    PENDING_APPROVAL = "PENDING_APPROVAL"       # 사용자 승인 대기 ⭐ (HITL)
    SOLVED = "SOLVED"                           # 정밀 좌표 계산 완료 (Python)
    VALIDATED = "VALIDATED"                     # 도면 간섭/정합성 최종 검증 완료
    COMPLETED = "COMPLETED"                     # CAD 전송 및 S3 KMS 저장 완료

class AuditLogEntry(BaseModel):
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat())
    phase: str
    action: str
    details: str

class ElectricAgentState(BaseModel):
    """LangGraph 및 Redis를 관통하는 단일 세션 상태(State) 페이로드"""
    session_id: str
    org_id: str
    device_id: str
    current_phase: WorkflowPhase = WorkflowPhase.INIT
    user_query: Optional[str] = None      # 사용자의 자유 질문
    ai_response: Optional[str] = None     # AI의 답변
    chat_history: List[Dict[str, str]] = Field(default_factory=list) # 대화 이력
    
    # 데이터 파이프라인 (OOM 방지 클레임 체크 패턴)
    raw_drawing_data_path: Optional[str] = None  # S3 경로 (원본 데이터)
    active_object_ids: List[str] = Field(default_factory=list)
    mapped_entities: List[Dict[str, Any]] = Field(default_factory=list)
    topology_graph: Dict[str, Any] = Field(default_factory=dict)
    
    # RAG 및 분석 결과
    retrieved_docs: List[Dict[str, Any]] = Field(default_factory=list)
    interpreted_rules: List[Dict[str, Any]] = Field(default_factory=list)
    violations: List[Dict[str, Any]] = Field(default_factory=list)
    proposed_fixes: List[Dict[str, Any]] = Field(default_factory=list)
    
    # 추적 로그
    audit_logs: List[AuditLogEntry] = Field(default_factory=list)


# ==========================================
# 2. LLM Sub-Agent Tools (Interpreter & Planner 위주로 재편)
# ==========================================

ELECTRIC_SUB_AGENT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_kec_and_specs",
            "description": "[Search 레이어] AWS RDS(PGVector)에서 KEC 규정 및 조직의 임시 시방서를 검색합니다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "검색할 규정 키워드 (예: 차단기 이격거리)"},
                    "domain": {"type": "string", "default": "electric"}
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "interpret_regulations",
            "description": "[Law 레이어] 검색된 법규를 바탕으로 현재 매핑된 설비의 기준 수치(이격거리, 허용전류 등)를 해석합니다.",
            "parameters": {
                "type": "object",
                "properties": {
                    "regulation_text": {"type": "string", "description": "검색된 법규 원문"}
                },
                "required": ["regulation_text"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "plan_modification",
            "description": "[Modification 레이어] 파이썬(Evaluator)이 찾아낸 위반 항목을 해결하기 위한 논리적 수정 방향을 기획합니다. (예: X축 이동)",
            "parameters": {
                "type": "object",
                "properties": {
                    "violation_id": {"type": "string", "description": "위반 항목 ID"},
                    "strategy": {"type": "string", "description": "제안하는 수정 논리 (절대 수치 계산 제외)"}
                },
                "required": ["violation_id", "strategy"]
            }
        }
    }
]