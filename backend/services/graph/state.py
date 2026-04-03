"""
File    : backend/services/graph/state.py
Author  : 양창일
WBS     : AI-01
Create  : 2026-04-03
Description :
    LangGraph 그래프 전체에서 공유하는 상태(State) 정의.
    모든 노드는 GraphState를 입력받아 업데이트된 GraphState를 반환한다.

    흐름:
        EntityParser → [ElecNode | PipeNode | ArchNode | FireNode] (병렬) → AnnotationGen

TODO(양창일):
    - 복수 에이전트 선택 시 병렬 실행 결과 합산 필드 추가
"""

from typing import Any
from typing_extensions import TypedDict


class GraphState(TypedDict):
    # 입력
    session_id: str
    agent_types: list[str]          # 선택된 에이전트 ["전기", "배관"] 등
    message: str                    # 사용자 질의
    cad_json: dict[str, Any]        # C#에서 추출한 원본 CAD JSON

    # EntityParser 출력 → 이후 노드 공유
    entities: dict[str, Any]        # 파싱된 엔티티 (레이어, 블록, 치수 등)

    # 각 에이전트 노드 출력 (도메인별)
    agent_results: list[dict]       # [{"agent": "전기", "violations": [...], "reply": "..."}]

    # AnnotationGen 출력
    annotations: list[dict]         # RevCloud 생성에 필요한 좌표/색상/텍스트 데이터

    # 최종 응답
    final_reply: str
    violations: list[dict]
    sources: list[str]
