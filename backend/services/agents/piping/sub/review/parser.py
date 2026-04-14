"""
File    : backend/services/agents/piping/sub/review/parser.py
Author  : 송주엽
Create  : 2026-04-09
Description : 배관 도면 JSON 데이터를 검증·정규화하여 ComplianceAgent가 소비할 수 있는 구조체로 변환

Modification History :
    - 2026-04-09 (송주엽) : 도면 JSON 정규화 파서 로직 작성
"""

import json
from typing import Any


class ParserAgent:
    REQUIRED_FIELDS = {"id", "type", "position", "diameter"}

    def parse(self, layout_data: str | dict) -> dict:
        """
        원시 도면 데이터를 받아 유효 요소만 추출합니다.
        - 필수 필드 누락 요소 필터링
        - 관경(diameter) 수치 정규화 (문자열 → float mm)
        - 기울기(slope) 단위 통일 (% → float)
        """
        try:
            data = json.loads(layout_data) if isinstance(layout_data, str) else layout_data
        except (json.JSONDecodeError, TypeError):
            return {"elements": [], "error": "layout_data 파싱 실패"}

        parsed = []
        for item in data.get("elements", []):
            if not self.REQUIRED_FIELDS.issubset(item.keys()):
                continue

            parsed.append({
                "id": item["id"],
                "type": item["type"],
                "position": item["position"],
                "diameter_mm": self._to_float(item["diameter"]),
                "pressure_mpa": self._to_float(item.get("pressure", 0)),
                "slope_pct": self._to_float(item.get("slope", 0)),
                "material": item.get("material", "UNKNOWN"),
            })

        return {"elements": parsed}

    @staticmethod
    def _to_float(value: Any) -> float:
        try:
            return float(str(value).replace("mm", "").replace("MPa", "").replace("%", "").strip())
        except (ValueError, TypeError):
            return 0.0
