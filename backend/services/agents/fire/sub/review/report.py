"""
File    : backend/services/agents/fire/sub/review/report.py
Author  : 김민정
Create  : 2026-04-15
Description : 검토 결과를 최종 리포트 형식으로 정리합니다.

Modification History:
    - 2026-04-15 (김민정) : 위반 데이터 및 통계 정보를 포함한 리포트 생성 로직 구현
"""

class ReportAgent:
    def execute(self, violations: list, fixes: list) -> dict:
        """
        위반 사항(violations)과 수정 제안(fixes)을 통합하여 
        최종 ReviewResult 규격에 맞는 리포트 객체를 생성합니다.
        """
        # 위반 심각도별 통계 계산 (예시)
        critical_count = len([v for v in violations if v.get("severity") == "CRITICAL"])
        warning_count = len(violations) - critical_count

        return {
            "summary": {
                "total_count": len(violations),
                "critical": critical_count,
                "warning": warning_count,
                "message": f"검토 결과 총 {len(violations)}건의 사항이 발견되었습니다. (심각: {critical_count}건, 일반: {warning_count}건)"
            },
            "results": violations,
            "suggested_fixes": fixes,
            "status": "COMPLETED"
        }
