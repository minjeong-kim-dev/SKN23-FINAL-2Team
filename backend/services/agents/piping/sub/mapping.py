"""
File    : backend/services/agents/piping/sub/mapping.py
Author  : 송주엽
Create  : 2026-04-09
Description : 도면 레이어·블록 이름을 배관 전문 용어로 변환합니다 (도면 로드 시 1회 실행).
              DB의 mapping_rules + standard_terms 테이블에서 조직별 매핑을 우선 로드하고,
              없으면 내장 기본 사전을 사용합니다.

Modification History :
    - 2026-04-09 (송주엽) : 도면 전문 용어 매핑(Mapping) 처리 로직 작성
    - 2026-04-14 (송주엽) : org_id 파라미터 추가, mapping_rules + standard_terms DB 연동
"""

import json
import logging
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
    - org_id가 주어지면 DB의 mapping_rules + standard_terms 테이블에서 조직별 커스텀 룰을 로드
    - 기본 사전 → DB 룰 → custom_term_map 순으로 병합 (오른쪽이 우선)
    """

    def __init__(
        self,
        org_id: str | None = None,
        custom_term_map: dict[str, str] | None = None,
        db=None,
    ):
        db_term_map = self._load_from_db(org_id, db=db) if org_id else {}
        self.term_map: dict[str, str] = {
            **_DEFAULT_TERM_MAP,
            **db_term_map,
            **(custom_term_map or {}),
        }

    @staticmethod
    def _load_from_db(org_id: str, db=None) -> dict[str, str]:
        """
        mapping_rules 테이블에서 piping 도메인 룰을 로드하여
        {source_key: standard_name} 딕셔너리로 반환합니다.
        db가 주어지면 해당 세션을 재사용하고, 없으면 새 SessionLocal을 생성합니다.
        """
        from backend.models.schema import MappingRule, StandardTerm
        from sqlalchemy import select

        own_db = db is None
        if own_db:
            from backend.core.database import SessionLocal
            db = SessionLocal()
        try:
            stmt = (
                select(MappingRule.source_key, StandardTerm.standard_name)
                .join(StandardTerm, MappingRule.standard_term_id == StandardTerm.id)
                .where(MappingRule.domain_type == "piping")
                .where(MappingRule.is_active == True)
                .where(MappingRule.org_id == org_id)
            )
            rows = db.execute(stmt).all()
            result = {row.source_key: row.standard_name for row in rows}
            if result:
                logging.info(f"[MappingAgent] DB에서 {len(result)}개 매핑 룰 로드 (org_id={org_id})")
            return result
        except Exception as e:
            logging.warning(f"[MappingAgent] DB 매핑 로드 실패, 기본값 사용: {e}")
            return {}
        finally:
            if own_db:
                db.close()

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
