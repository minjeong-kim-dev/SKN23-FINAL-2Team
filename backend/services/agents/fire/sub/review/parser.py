"""
File    : backend/services/agents/fire/sub/review/parser.py
Author  : 김민정
Create  : 2026-04-15
Description : 도면 데이터에서 소방 설비 객체들의 좌표 및 메타데이터를 추출합니다.

Modification History:
    - 2026-04-15 (김민정) : 도면 엔티티 기하 정보 및 속성 데이터 파싱 로직 구현
"""

import json
import logging

class ParserAgent:
    def execute(self, drawing_data: dict | str) -> dict:
        """
        도면 엔티티에서 분석에 필요한 핵심 필드(좌표, 유형, 레이어 등)만 정제합니다.
        이 메서드는 WorkflowHandler의 리뷰 파이프라인 시작점에서 호출됩니다.
        """
        if isinstance(drawing_data, str):
            try:
                drawing_data = json.loads(drawing_data)
            except json.JSONDecodeError:
                logging.error("[ParserAgent] 도면 데이터 파싱 실패: 유효하지 않은 JSON 형식")
                return {"error": "Invalid JSON", "parsed_entities": [], "total_count": 0}

        entities = drawing_data.get("entities", [])
        parsed_entities = []

        for entity in entities:
            # 후속 ComplianceAgent가 NFSC 기준을 체크하기 위해 꼭 필요한 정보만 추출
            parsed_entities.append({
                "id": entity.get("handle") or entity.get("object_id"),
                "standard_type": entity.get("standard_type"),
                "x": entity.get("x", 0.0),
                "y": entity.get("y", 0.0),
                "layer": entity.get("layer"),
                "metadata": entity.get("metadata", {})
            })

        return {
            "parsed_entities": parsed_entities,
            "total_count": len(parsed_entities),
            "status": "success"
        }