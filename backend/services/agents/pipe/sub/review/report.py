"""
File    : backend/services/agents/piping/sub/review/report.py
Author  : 송주엽
Create  : 2026-04-09
Description : ComplianceAgent의 위반 목록을 구조화된 리뷰 리포트로 포맷팅

Modification History :
    - 2026-04-09 (송주엽) : 위반 항목 구조화 리뷰 서식 템플릿 구현
"""

from datetime import datetime, timezone


class ReportAgent:
    def generate(self, violations: list, drawing_id: str = "") -> dict:
        """
        위반 목록을 받아 요약 통계와 항목별 상세 리포트를 반환합니다.
        """
        summary = self._summarize(violations)
        items = [self._format_item(v, idx + 1) for idx, v in enumerate(violations)]

        return {
            "drawing_id": drawing_id,
            "generated_at": datetime.now(tz=timezone.utc).isoformat(),
            "total_violations": len(violations),
            "summary": summary,
            "items": items,
        }

    @staticmethod
    def _summarize(violations: list) -> dict:
        counts: dict[str, int] = {}
        for v in violations:
            vtype = v.get("violation_type", "UNKNOWN")
            counts[vtype] = counts.get(vtype, 0) + 1
        return counts

    @staticmethod
    def _format_item(violation: dict, seq: int) -> dict:
        item = {
            "seq": seq,
            "equipment_id": violation.get("equipment_id"),
            "violation_type": violation.get("violation_type"),
            "reference_rule": violation.get("reference_rule"),
            "current_value": violation.get("current_value"),
            "required_value": violation.get("required_value"),
            "reason": violation.get("reason"),
        }
        pa = violation.get("proposed_action")
        if isinstance(pa, dict) and pa:
            item["proposed_action"] = pa
        return item
