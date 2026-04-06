"""
File : backend/api/schemas/chat.py
Author : 양창일
Create : 2026-04-03
Description : 채팅 API 요청/응답 스키마

Modification History :
    - 2026-04-06 (김다빈) : annotated_entities 추가 (RES-01~07)
"""

from pydantic import BaseModel
from typing import Any
import uuid


class ChatRequest(BaseModel):
    session_id: uuid.UUID
    agent_type: str        # 전기 / 배관 / 건축 / 소방 / 범용QC / 자유질의
    message: str
    cad_data: dict[str, Any] | None = None   # C#에서 추출한 CAD JSON


# ── annotated_entities 관련 모델 ─────────────────────────────────────────

class AutoFix(BaseModel):
    """C#이 도면에 직접 적용할 수정 정보."""
    type: str                        # ATTRIBUTE | LAYER | TEXT
    attribute_tag: str | None = None # ATTRIBUTE 타입일 때 블록 속성 태그명
    property: str | None = None      # PROPERTY 타입일 때 속성명
    new_value: str                   # 변경할 값


class ViolationInfo(BaseModel):
    id: str                          # "V001" 형태의 고유 ID
    severity: str                    # Critical | Major | Minor
    rule: str                        # 근거 조항 (예: "KEC 142.6")
    description: str                 # 위반 내용
    suggestion: str                  # 권장 수정 방법
    auto_fix: AutoFix | None = None  # C# 자동 수정 정보 (가능한 경우)


class BoundingBox(BaseModel):
    x1: float
    y1: float
    x2: float
    y2: float


class AnnotatedEntity(BaseModel):
    """
    EXT-01이 추출한 원본 entity 구조에 violation 필드를 추가.
    violation 없는 entity는 포함하지 않아도 됨.
    """
    handle: str                      # AutoCAD 객체 핸들 (16진수 문자열)
    type: str                        # LINE | ARC | BLOCK | MTEXT | DIMENSION 등
    layer: str
    bbox: BoundingBox | None = None  # RevCloud 생성용 바운딩 박스
    violation: ViolationInfo | None = None


# ── API 스키마 ───────────────────────────────────────────────────────────

class ChatResponse(BaseModel):
    session_id: uuid.UUID
    reply: str
    violations: list[dict] = []              # 요약용 위반 목록 (기존 유지)
    sources: list[str] = []                  # RAG 참조 출처
    annotated_entities: list[AnnotatedEntity] = []  # C# RevCloud 생성용
