"""
File    : backend/services/agents/piping/sub/mapping.py
Author  : 송주엽
Create  : 2026-04-09
Description : 도면 레이어·블록 이름을 배관 전문 용어로 변환합니다 (도면 로드 시 1회 실행).
              ParserAgent가 객체를 추출하기 전에 용어 사전을 구성합니다.

Modification History :
    - 2026-04-09 (송주엽) : 도면 전문 용어 매핑(Mapping) 처리 로직 작성
"""

import json
import re


# 레이어·블록 접두어 → 배관 전문 용어 매핑 기본 사전
_DEFAULT_TERM_MAP: dict[str, str] = {
    "GV":   "게이트밸브",
    "BV":   "볼밸브",
    "CV":   "체크밸브",
    "BFV":  "버터플라이밸브",
    "RV":   "릴리프밸브",
    "PRV":  "감압밸브",
    "PMP":  "펌프",
    "HX":   "열교환기",
    "STR":  "스트레이너",
    "FLG":  "플랜지",
    "ELB":  "엘보",
    "TEE":  "티",
    "RED":  "리듀서",
    "CAP":  "캡",
    "EXP":  "신축이음",
    "HGR":  "행거",
    "SHG":  "내진행거",
    "INS":  "보온재",
    "FSL":  "방화충전",
}


class MappingAgent:
    """
    도면의 레이어명·블록명을 파싱해 배관 전문 용어 사전을 구성합니다.
    ParserAgent와 ComplianceAgent가 이 사전을 참조해 객체를 식별합니다.
    """

    def __init__(self, custom_term_map: dict[str, str] | None = None):
        self.term_map: dict[str, str] = {**_DEFAULT_TERM_MAP, **(custom_term_map or {})}

    def execute(self, layer_block_data: str | dict) -> dict:
        """
        layer_block_data: {"layers": [...], "blocks": [...]} 형태의 JSON
        반환: {"term_map": {"GV-50": "게이트밸브 50A", ...}, "unmapped": [...]}
        """
        try:
            data = json.loads(layer_block_data) if isinstance(layer_block_data, str) else layer_block_data
        except (json.JSONDecodeError, TypeError):
            return {"term_map": {}, "unmapped": [], "error": "layer_block_data 파싱 실패"}

        resolved: dict[str, str] = {}
        unmapped: list[str] = []

        all_names = data.get("layers", []) + data.get("blocks", [])

        for name in all_names:
            label = self._resolve(name)
            if label:
                resolved[name] = label
            else:
                unmapped.append(name)

        return {"term_map": resolved, "unmapped": unmapped}

    def _resolve(self, name: str) -> str | None:
        """
        블록·레이어명에서 접두어와 구경(숫자)을 파싱해 용어를 반환합니다.
        예: "GV-50" → "게이트밸브 50A"
            "PMP-01" → "펌프 #01"
        """
        # 접두어 추출 (숫자·특수문자 이전까지)
        match = re.match(r"^([A-Za-z]+)", name)
        if not match:
            return None

        prefix = match.group(1).upper()
        term = self.term_map.get(prefix)
        if not term:
            return None

        # 구경(숫자) 추출 시도
        size_match = re.search(r"(\d+)$", name)
        if size_match:
            size = size_match.group(1)
            # 접두어가 설비(PMP, HX 등)이면 번호, 배관이면 구경(A)
            suffix = f" #{size}" if prefix in {"PMP", "HX", "STR"} else f" {size}A"
            return f"{term}{suffix}"

        return term
