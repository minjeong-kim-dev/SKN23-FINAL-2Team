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
    - 2026-04-15 (송주엽) : DB 전체 컬럼 활용 (rule_type, style_config, standard_term_id),
                            rule_type별 매핑 로직 분기, style_map 반환 추가
    - 2026-04-15 (송주엽) : org_id 단위 TTL 인메모리 캐시 추가 (DB 반복 조회 방지)
"""

import json
import logging
import re
import threading
import uuid
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any


# ─── DB 룰 엔트리 ────────────────────────────────────────────────────────────
@dataclass
class _RuleEntry:
    """mapping_rules 테이블의 단일 행을 표현합니다."""
    id: str
    source_key: str
    standard_name: str
    rule_type: str          # "PREFIX" | "EXACT" | "LAYER" | "BLOCK" | "ENTITY_TYPE"
    style_config: dict = field(default_factory=dict)
    standard_term_id: str = ""
    layer_role: str = ""    # "arch" | "mep" | "aux" | "" (미지정)


def _is_valid_uuid_str(s: str) -> bool:
    try:
        uuid.UUID(str(s).strip())
        return True
    except (ValueError, TypeError, AttributeError):
        return False


# ─── 모듈 레벨 싱글턴 동기 엔진 ────────────────────────────────────────────────
# lru_cache 호출마다 새 엔진을 만들지 않도록 한 번만 생성·재사용한다.
# pool_size=3/max_overflow=2 → 다중 워커에서도 연결 고갈 방지.
_sync_engine = None
_sync_engine_lock = threading.Lock()


def _get_sync_engine():
    global _sync_engine
    if _sync_engine is None:
        with _sync_engine_lock:
            if _sync_engine is None:
                from sqlalchemy import create_engine
                from backend.core.config import settings
                _sync_engine = create_engine(
                    settings.DATABASE_URL.replace("postgresql+asyncpg", "postgresql"),
                    pool_pre_ping=True,
                    pool_size=3,
                    max_overflow=2,
                )
                logging.info("[MappingAgent] 싱글턴 동기 DB 엔진 초기화 완료 (pool_size=3)")
    return _sync_engine


# ─── lru_cache 기반 모듈 레벨 캐시 ───────────────────────────────────────────
# 캐시 키: org_id (str) — UUID이므로 hashable, 조직별로 독립 슬롯 차지
# maxsize=100 → 최대 100개 조직의 룰을 동시에 메모리에 유지
# 반환값을 tuple로 고정: list는 캐시된 후 외부에서 변경될 위험이 있으므로 불변 타입 사용

@lru_cache(maxsize=100)
def _fetch_rules_cached(org_id: str) -> tuple:
    """
    org_id 단위로 캠싱된 DB 매핑 룰 조회.
    - 같은 org_id로 재호출 시 DB 조회 없이 메모리에서 즉시 반환
    - 캐시 무효화는 invalidate_mapping_cache()로 처리
    - 이 함수는 lru_cache 내부에서 직접 동기 DB 세션을 염고 닫습니다.
      (async SessionLocal에 .execute()를 동기 호출하면 TypeError가 발생하므로
       sqlalchemy create_engine 기반 동기 세션을 사용합니다)
    """
    # 캐시 상태 로깅 (cache miss 시에만 실행)
    info = _fetch_rules_cached.cache_info()
    logging.info(
        "[MappingAgent] 캐시 miss — DB 조회 시작 (org_id=%s, hits=%d, misses=%d, size=%d/%d)",
        org_id, info.hits, info.misses, info.currsize, info.maxsize,
    )
    try:
        from sqlalchemy import select
        from sqlalchemy.orm import Session
        from backend.models.schema import MappingRule, StandardTerm

        engine = _get_sync_engine()
        with Session(engine) as db:
            stmt = (
                select(
                    MappingRule.id,
                    MappingRule.source_key,
                    MappingRule.rule_type,
                    MappingRule.style_config,
                    MappingRule.standard_term_id,
                    MappingRule.layer_role,
                    StandardTerm.standard_name,
                )
                .join(StandardTerm, MappingRule.standard_term_id == StandardTerm.id)
                .where(MappingRule.domain == "piping")
                .where(MappingRule.is_active == True)
                .where(MappingRule.org_id == org_id)
            )
            rows = db.execute(stmt).all()
            rules = tuple(
                _RuleEntry(
                    id=row.id,
                    source_key=row.source_key,
                    standard_name=row.standard_name,
                    rule_type=row.rule_type or "PREFIX",
                    style_config=row.style_config or {},
                    standard_term_id=row.standard_term_id or "",
                    layer_role=row.layer_role or "",
                )
                for row in rows
            )
        logging.info(
            "[MappingAgent] DB 조회 완료 — %d개 룰 캐싱 (org_id=%s)", len(rules), org_id
        )
        return rules
    except Exception as e:
        logging.warning("[MappingAgent] DB 매핑 로드 실패, 기본값 사용: %s", e)
        return ()


def get_layer_role_map(org_id: str | None) -> dict[str, str]:
    """
    DB에서 명시적으로 layer_role이 지정된 레이어명 → 역할("arch"/"mep"/"aux") 맵을 반환합니다.
    arch_pipe_layer_split.py가 휴리스틱 분류보다 우선하여 사용합니다.

    캐시된 _fetch_rules_cached 결과를 재사용하므로 추가 DB 쿼리 없음.
    반환: {"A-WALL": "arch", "L1": "mep", ...}
    """
    oid = (org_id or "").strip()
    if not (oid and _is_valid_uuid_str(oid)):
        return {}
    rules = _fetch_rules_cached(oid)
    role_map: dict[str, str] = {}
    for rule in rules:
        role = (rule.layer_role or "").strip().lower()
        if role in {"arch", "mep", "aux"} and rule.source_key:
            role_map[rule.source_key] = role
    return role_map


def compute_unmapped_layer_names(
    drawing_data: dict[str, Any],
    org_id: str | None,
) -> list[str]:
    """
    정규화된 도면 JSON에 대해 MappingAgent.execute와 동일한 기준의 미매핑 레이어·블록명.
    (순서 유지, 중복 제거)
    """
    oid = (org_id or "").strip()
    mapper = MappingAgent(org_id=oid if _is_valid_uuid_str(oid) else None)
    mr = mapper.execute(drawing_data)
    raw = mr.get("unmapped") or []
    if not isinstance(raw, list):
        return []
    seen: set[str] = set()
    out: list[str] = []
    for x in raw:
        s = str(x).strip() if x is not None else ""
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def invalidate_mapping_cache(org_id: str | None = None) -> None:
    """
    캐시를 강제로 무효화합니다.
    - org_id 지정 또는 None 모두 전체 캐시 클리어
      (lru_cache는 per-key 삭제를 지원하지 않으므로 전체 클리어 후 재빌드)
    - 관리자가 매핑 룰을 수정한 직후 호출하세요.
    """
    before = _fetch_rules_cached.cache_info()
    _fetch_rules_cached.cache_clear()
    logging.info(
        "[MappingAgent] 매핑 캐시 전체 무효화 (org_id=%s) — 무효화 전: hits=%d misses=%d size=%d",
        org_id if org_id else "ALL",
        before.hits, before.misses, before.currsize,
    )


def get_mapping_cache_stats() -> dict:
    """현재 캐시 히트율 등 모니터링 정보를 반환합니다."""
    info = _fetch_rules_cached.cache_info()
    total = info.hits + info.misses
    hit_rate = round(info.hits / total * 100, 1) if total else 0.0
    return {
        "hits": info.hits,
        "misses": info.misses,
        "hit_rate_pct": hit_rate,
        "currsize": info.currsize,
        "maxsize": info.maxsize,
    }


# ─── 기본 사전 (PREFIX 룰) ────────────────────────────────────────────────────
_DEFAULT_PREFIX_MAP: dict[str, str] = {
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

# CAD 엔티티 타입 기본 한국어 매핑 (ENTITY_TYPE 룰)
_DEFAULT_ENTITY_TYPE_MAP: dict[str, str] = {
    "LINE":        "선",
    "CIRCLE":      "원",
    "ARC":         "호",
    "POLYLINE":    "폴리선",
    "SPLINE":      "스플라인",
    "ELLIPSE":     "타원",
    "BLOCK":       "블록",
    "MTEXT":       "다중행문자",
    "TEXT":        "문자",
    "DIMENSION":   "치수",
    "HATCH":       "해치",
    "SOLID":       "솔리드",
    "MLEADER":     "다중지시선",
}

# 설비류 접두어 (번호 접미사 형식으로 표시)
_EQUIPMENT_PREFIXES = {"PMP", "HX", "STR"}

# CAD 제도 보조용 레이어 — 설비가 아니므로 매핑 대상에서 제외
# 주의: "0"(기본 레이어)은 실제 설비 엔티티가 배치될 수 있으므로 제외하지 않음
_IGNORE_LAYERS: set[str] = {
    "DEFPOINTS",
    "DIM", "DIMENSION", "DIMS",
    "CEN", "CENTER", "CENTRE",
    "HAT", "HATCH",
    "ANNO", "ANNOTATION",
    "TITLE", "TITLEBLOCK", "FRAME", "BORDER",
    "GRID",
    "FINISH",
    "VIEWPORT", "VPORT",
    "XREF", "X-REF",
    "HIDDEN", "PHANTOM", "DASHED",
    "NOTE", "NOTES", "LABEL",
    "AI_REVIEW", "AI_RESULT", "AI_CLOUD",
    "SECTION", "DETAIL",
    "CURTAIN", "MULLION",
}

_IGNORE_LAYER_RE = re.compile(
    r"^(?:"
    r"Z_\w+|"              # Z_ 접두어 (Z_DOT, Z_LINE ...)
    r"AI_\w+|"             # AI_ 접두어 (AI_REVIEW, AI_RESULT ...)
    r"\$\d+\$\w+|"         # $0$로 시작하는 xref 레이어
    r"\w+\$\d*\$\w+|"      # XREF 의존 레이어 (A$C63EB58DB 등)
    r"A-\w+|"              # AIA 건축 레이어 (A-WALL, A-DOOR ...)
    r"S-\w+"               # 구조 레이어 (S-BEAM, S-SLAB ...)
    r")$",
    re.IGNORECASE,
)


def _is_ignored_layer(name: str) -> bool:
    upper = name.upper()
    return upper in _IGNORE_LAYERS or bool(_IGNORE_LAYER_RE.match(upper))


class MappingAgent:
    """
    도면의 레이어명·블록명·엔티티타입을 파싱해 배관 전문 용어 사전을 구성합니다.

    rule_type별 처리:
      - PREFIX      : source_key를 접두어로 사용, 뒤에 붙은 숫자로 구경/번호 추가
      - EXACT       : source_key와 name이 완전 일치할 때 매핑
      - LAYER       : 레이어명 전용 정확 매핑
      - BLOCK       : 블록명 전용 정확 매핑
      - ENTITY_TYPE : CAD 엔티티 타입(LINE, CIRCLE 등) 매핑

    org_id가 주어지면 DB의 mapping_rules + standard_terms 테이블에서 조직별 커스텀 룰을 로드하고,
    기본 사전 → DB 룰 → custom_term_map 순으로 병합합니다 (오른쪽 우선).
    """

    def __init__(
        self,
        org_id: str | None = None,
        custom_term_map: dict[str, str] | None = None,
        db=None,
    ):
        # DB 룰 로드 (캐시 히트 시 DB 조회 생략) — org_id 는 UUID 열과만 호환. "unknown" 등은 DB 스킵
        oid = (org_id or "").strip()
        self._db_rules: list[_RuleEntry] = (
            self._get_rules(oid, db=db) if oid and _is_valid_uuid_str(oid) else []
        )

        # rule_type별 인덱스 구성
        self._exact_map: dict[str, _RuleEntry] = {}      # EXACT / LAYER / BLOCK
        self._prefix_map: dict[str, _RuleEntry] = {}     # PREFIX
        self._entity_type_map: dict[str, _RuleEntry] = {}  # ENTITY_TYPE

        for rule in self._db_rules:
            rt = (rule.rule_type or "PREFIX").upper()
            if rt in {"EXACT", "LAYER", "BLOCK"}:
                self._exact_map[rule.source_key] = rule
            elif rt == "ENTITY_TYPE":
                self._entity_type_map[rule.source_key.upper()] = rule
            else:  # PREFIX (기본)
                self._prefix_map[rule.source_key.upper()] = rule

        # 최종 접두어 사전: 기본 → DB PREFIX 룰 → custom 순으로 병합
        db_prefix_terms = {k: v.standard_name for k, v in self._prefix_map.items()}
        self.term_map: dict[str, str] = {
            **_DEFAULT_PREFIX_MAP,
            **db_prefix_terms,
            **(custom_term_map or {}),
        }

        # 엔티티 타입 사전: 기본 → DB ENTITY_TYPE 룰 순으로 병합
        db_entity_terms = {k: v.standard_name for k, v in self._entity_type_map.items()}
        self.entity_type_map: dict[str, str] = {
            **_DEFAULT_ENTITY_TYPE_MAP,
            **db_entity_terms,
        }

    # ─── 캐시 조회 ───────────────────────────────────────────────────────────
    @staticmethod
    def _get_rules(org_id: str, db=None) -> list[_RuleEntry]:  # noqa: ARG004
        """
        모듈 레벨 lru_cache(_fetch_rules_cached)를 통해 룰을 반환합니다.
        db 파라미터는 하위 호환성을 위해 유지하지만 사용하지 않습니다.
        캐시 함수가 자체 세션을 열고 닫기 때문입니다.
        """
        return list(_fetch_rules_cached(org_id))

    # ─── 실행 ─────────────────────────────────────────────────────────────────
    def execute(self, layer_block_data: str | dict) -> dict:
        """
        layer_block_data: {
            "layers": [...],          # 레이어명 목록
            "blocks": [...],          # 블록명 목록
            "entity_types": [...]     # CAD 엔티티 타입 목록 (선택)
        } 형태의 JSON (문자열 또는 dict)

        반환: {
            "term_map":   {"GV-50": "게이트밸브 50A", ...},
            "style_map":  {"GV-50": {"color": 1, ...}, ...},   # style_config가 있을 때만
            "entity_type_map": {"LINE": "선", ...},
            "unmapped":   [...]
        }
        """
        try:
            data = (
                json.loads(layer_block_data)
                if isinstance(layer_block_data, str)
                else layer_block_data
            )
        except (json.JSONDecodeError, TypeError):
            return {
                "term_map": {},
                "style_map": {},
                "entity_type_map": {},
                "unmapped": [],
                "error": "layer_block_data 파싱 실패",
            }

        resolved: dict[str, str] = {}
        style_map: dict[str, dict] = {}
        unmapped: list[str] = []

        # 레이어·블록명 처리 — str이면 그대로, dict이면 name/layer_name 키에서 추출
        def _to_name(item) -> str:
            if isinstance(item, str):
                return item
            if isinstance(item, dict):
                return str(item.get("name") or item.get("layer_name") or item.get("block_name") or "")
            return str(item)

        raw_layers = data.get("layers", [])
        raw_blocks = data.get("blocks", [])
        # entities에서 블록명 추출 (blocks 키가 없을 경우 대비)
        if not raw_blocks:
            raw_blocks = [
                e.get("block_name") or e.get("name", "")
                for e in data.get("entities", [])
                if e.get("type") in ("INSERT", "BLOCK")
            ]
        all_names = [_to_name(x) for x in raw_layers + raw_blocks if x]
        skipped: list[str] = []
        for name in all_names:
            if _is_ignored_layer(name):
                skipped.append(name)
                continue
            label, style = self._resolve(name)
            if label:
                resolved[name] = label
                if style:
                    style_map[name] = style
            else:
                unmapped.append(name)
        if skipped:
            logging.info("[MappingAgent] 보조 레이어 %d건 스킵: %s", len(skipped), skipped[:10])

        # 엔티티 타입 매핑 (entity_types 키가 있을 때)
        entity_resolved: dict[str, str] = {}
        for et in data.get("entity_types", []):
            et_upper = et.upper()
            label = self.entity_type_map.get(et_upper)
            if label:
                entity_resolved[et] = label

        return {
            "term_map": resolved,
            "style_map": style_map,
            "entity_type_map": entity_resolved,
            "unmapped": unmapped,
        }

    # ─── 내부 해석 ────────────────────────────────────────────────────────────
    def _resolve(self, name: str) -> tuple[str | None, dict]:
        """
        블록·레이어명을 해석해 (전문용어, style_config) 튜플을 반환합니다.

        처리 순서:
          1. EXACT / LAYER / BLOCK 룰 (완전 일치 우선)
          2. PREFIX 룰 (접두어 + 구경/번호 파싱)
        """
        # 1. 정확 매핑 (EXACT / LAYER / BLOCK)
        if name in self._exact_map:
            rule = self._exact_map[name]
            return rule.standard_name, rule.style_config

        # 2. 접두어 기반 매핑 (PREFIX)
        match = re.match(r"^([A-Za-z]+)", name)
        if not match:
            return None, {}

        prefix = match.group(1).upper()

        # DB PREFIX 룰 우선, 없으면 기본 사전
        db_prefix_rule = self._prefix_map.get(prefix)
        term = db_prefix_rule.standard_name if db_prefix_rule else self.term_map.get(prefix)
        if not term:
            return None, {}

        style = db_prefix_rule.style_config if db_prefix_rule else {}

        # 구경/번호 추출
        size_match = re.search(r"(\d+)$", name)
        if size_match:
            size = size_match.group(1)
            suffix = f" #{size}" if prefix in _EQUIPMENT_PREFIXES else f" {size}A"
            return f"{term}{suffix}", style

        return term, style
