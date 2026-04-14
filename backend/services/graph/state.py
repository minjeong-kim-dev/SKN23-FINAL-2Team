"""
File    : backend/services/graph/state.py
Author  : 양창일
Create  : 2026-04-13
Description : AutoCAD 도면 법규 검토 AI 에이전트를 위한 LangGraph 상태 정의

Modification History :
    - 2026-04-13 (양창일) : AgentState TypedDict 초기 구조 작성
"""

from typing import Literal, NotRequired, TypedDict


# LangGraph 파이프라인이 현재 어느 단계에 있는지 나타내는 고정 문자열입니다.
# DB(JSONB)에 그대로 저장되므로 Enum 대신 Literal[str]을 사용합니다.
CurrentStep = Literal[
    "request_received",   # 사용자 요청을 막 받은 상태
    "drawing_parsed",     # CAD 도면 데이터 파싱 완료
    "laws_retrieved",     # 관련 법규/시방서 검색 완료
    "cross_checked",      # 도면 데이터와 법규를 교차 검증 완료
    "review_completed",   # 최종 검토 결과 생성 완료
    "query_completed",    # 시방서 조회 완료
    "pending_fix_review", # 사용자 수정 승인 대기 중 (HITL)
    "action_ready",       # 수정 명령 생성 완료
    "agent_completed",    # 에이전트 실행 완료
    "error",              # 오류 발생
]


# 현재 세션이 어떤 도메인(건축/전기/소방/배관)인지 나타냅니다.
DomainType = Literal["arch", "elec", "fire", "pipe"]


class SessionMeta(TypedDict):
    # chat_sessions.id
    # 세션 자체의 고유 식별자입니다.
    session_id: str

    # chat_sessions.domain_type
    # 현재 세션이 어느 도메인 에이전트인지 나타냅니다.
    domain_type: DomainType

    # chat_sessions.session_title
    # 사용자가 세션을 식별하기 쉽도록 붙인 제목입니다.
    session_title: str


class ChatMessageRef(TypedDict):
    # chat_messages.id
    # 원본 대화 로그를 다시 조회하기 위한 참조 키입니다.
    message_id: str

    # chat_messages.role
    # 메시지 작성 주체입니다. 예: "user", "assistant", "tool"
    role: str

    # 최근 문맥 유지를 위해 저장하는 짧은 메시지 내용입니다.
    # 전체 원문은 chat_messages 테이블에서 다시 조회할 수 있으므로,
    # context_state에는 필요한 범위만 유지하는 것을 권장합니다.
    content: str

    # 해당 메시지와 직접 연관된 CAD 객체 ID 목록입니다.
    # 예: ["door_101", "wall_a3", "pipe_p12"]
    active_object_ids: list[str]

    # 메시지에 포함된 tool 호출 이름 또는 tool 호출 요약입니다.
    # chat_messages.tool_calls의 경량 참조용 필드입니다.
    tool_calls: list[str]


class LawReference(TypedDict):
    # document_chunks 또는 temp_document_chunks의 PK입니다.
    chunk_id: str

    # 원문 문서의 PK입니다.
    # documents_s3.id 또는 temp_documents.id를 문자열로 보관합니다.
    document_id: str

    # 법규/시방서/기준 조항의 대표 참조명입니다.
    # 예: "건축법 시행령 제61조", "NFSC 103", "KEC 232.4"
    legal_reference: str

    # 다음 추론에 필요한 핵심 발췌문입니다.
    # 원문 전체 대신 일부만 저장하여 context_state를 가볍게 유지합니다.
    snippet: str

    # 검색 또는 리랭킹 점수입니다.
    # 유사도 기반 검색 결과를 후속 검토 단계에서 판단할 때 사용합니다.
    score: float

    # 이 법규가 어느 출처 유형에서 왔는지 표시합니다.
    # 예: "master", "temp"
    source_type: str


class ViolationItem(TypedDict):
    # 위반이 발생한 CAD 객체 ID입니다.
    object_id: str

    # 위반 유형 코드 또는 간단한 이름입니다.
    # 예: "DISTANCE_ERROR", "HEIGHT_ERROR", "AREA_EXCESS"
    violation_type: str

    # 위반 사유를 사람이 읽을 수 있게 설명한 문장입니다.
    reason: str

    # 판단 근거가 된 법규 참조명입니다.
    legal_reference: str

    # 수정 또는 보완 제안입니다.
    suggestion: str

    # 현재 도면 값입니다.
    # 예: "복도 폭 900mm"
    current_value: str

    # 요구 기준 값입니다.
    # 예: "복도 폭 1200mm 이상"
    required_value: str


class ReviewResult(TypedDict):
    # 최종적으로 위반 항목이 존재하는지 여부입니다.
    is_violation: bool

    # 검토 과정에서 식별된 위반 항목 목록입니다.
    violations: list[ViolationItem]

    # 전체 수정 제안 목록입니다.
    # violations 안에도 suggestion이 있지만, 사용자에게 한 번에 보여주기 위한
    # 요약 리스트를 별도로 둡니다.
    suggestions: list[str]

    # 최종 판단에 인용된 법규 참조명 목록입니다.
    referenced_laws: list[str]

    # 사용자에게 반환할 최종 자연어 응답입니다.
    final_message: str


class TurnSummary(TypedDict):
    # 몇 번째 질의/응답 턴인지 나타냅니다.
    turn_index: int

    # 사용자의 질문 의도를 한 줄로 정리한 값입니다.
    # 예: "복도 폭 규정 위반 여부 확인"
    user_intent: str

    # 이 턴에서 중점적으로 검토한 객체 ID 목록입니다.
    reviewed_object_ids: list[str]

    # 이 턴에서 검색된 법규 참조명 목록입니다.
    retrieved_law_refs: list[str]

    # 발견된 위반 요약입니다.
    # 예: ["복도 폭 부족", "방화문 이격거리 부족"]
    violations_found: list[str]

    # 제안한 수정 액션 요약입니다.
    # 예: ["복도 폭 300mm 확장", "방화문 위치 재배치"]
    suggested_actions: list[str]

    # 이 턴이 끝났을 때의 파이프라인 단계입니다.
    step_after_turn: CurrentStep


class PendingFix(TypedDict):
    # 사용자 선택/취소를 위한 고유 식별자 (UUID)
    fix_id: str

    # 수정 대상 설비 ID
    equipment_id: str

    # 위반 유형 코드
    violation_type: str

    # 수정 액션 코드 (예: move_entity, add_hanger)
    action: str

    # 사용자에게 보여줄 수정 설명
    description: str

    # ActionAgent에 전달할 원본 fix 데이터
    proposed_fix: dict


class AgentState(TypedDict):
    # 세션 메타 정보입니다.
    # chat_sessions의 고정 컬럼과 LangGraph 상태를 연결하는 식별 정보입니다.
    session_meta: SessionMeta

    # 사용자의 최신 질문 또는 요청 원문입니다.
    # 예: "이 도면에서 방화구획 위반이 있는지 확인해줘"
    user_request: str

    # CAD에서 추출한 도면 데이터입니다.
    # JSONB 저장을 고려하여 기본 타입만 사용합니다.
    # 예:
    # {
    #   "project_name": "A동 증축",
    #   "floor": "3F",
    #   "space_name": "복도",
    #   "area_m2": 35.2,
    #   "ceiling_height_mm": 2400,
    #   "usage": "업무시설",
    #   "object_count": 128,
    #   "objects": [
    #       {"object_id": "door_101", "type": "door", "width_mm": 900},
    #       {"object_id": "wall_a3", "type": "wall", "length_mm": 5400}
    #   ]
    # }
    drawing_data: dict

    # 검색된 관련 법규/시방서 목록입니다.
    # 원문 전체가 아니라 chunk 기반 참조 정보만 유지합니다.
    retrieved_laws: list[LawReference]

    # 에이전트의 최종 검토 결과입니다.
    review_result: ReviewResult

    # 현재 LangGraph 파이프라인 단계입니다.
    current_step: CurrentStep

    # 최근 문맥 유지를 위한 메시지 참조 목록입니다.
    # 원본 전체는 chat_messages에 저장하고,
    # context_state에는 최근 20개 정도만 유지하는 것을 전제로 합니다.
    recent_chat_history: list[ChatMessageRef]

    # 각 턴에서 서브에이전트들이 만든 핵심 요약입니다.
    # 대화가 20턴 이상 길어지더라도 전체 원문에 과도하게 의존하지 않도록 돕습니다.
    turn_summaries: list[TurnSummary]

    # 현재 검토 대상으로 활성화된 CAD 객체 ID 목록입니다.
    # 예: 사용자가 특정 문, 벽, 배관 라인만 지정해 질문했을 때 사용합니다.
    active_object_ids: list[str]

    # 최근 문맥에 해당하는 chat_messages PK 목록입니다.
    # 필요 시 원본 대화를 다시 조회하기 위한 포인터 역할을 합니다.
    recent_message_ids: list[str]

    # 선택 필드: 추후 확장용 메타 정보입니다.
    # 예: {"device_id": "...", "license_id": "...", "org_id": "..."}
    session_extra: NotRequired[dict]

    # 선택 필드: 에이전트 내부 디버깅 또는 실행 메타데이터입니다.
    # 예: {"retriever_latency_ms": 82, "llm_model": "qwen3.5-27b-qlora"}
    runtime_meta: NotRequired[dict]

    # HITL: 검토 완료 후 사용자 승인을 기다리는 수정 항목 목록
    # 사용자가 일부만 선택하거나 취소할 수 있으며, /agent/fixes/confirm 으로 갱신합니다.
    pending_fixes: NotRequired[list[PendingFix]]
