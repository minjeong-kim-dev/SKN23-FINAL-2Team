"""
File    : backend/services/agents/common/mapping.py
Author  : 송주엽
Create  : 2026-04-24
Description : 4개 도메인(pipe/elec/fire/arch) 공통 CAD 레이어·블록 매핑 엔진.
              DB의 mapping_rules + standard_terms 테이블에서 org_id·domain별 룰을 로드하고
              lru_cache로 캐싱한다. 각 도메인 MappingAgent는 BaseMappingAgent를 상속하여
              DOMAIN 상수만 오버라이드하면 동일 로직을 재사용할 수 있다.
"""

import json
import logging
import re
import threading
import uuid
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

# ─── _resolve() 전용 모듈 레벨 컴파일 정규식 ─────────────────────────────────
# re.match/search를 호출할 때마다 Python 내부 캐시를 거치는 오버헤드를 제거한다.
_PREFIX_PATTERN = re.compile(r"^([A-Za-z]+)")
_SIZE_PATTERN   = re.compile(r"(\d+)$")

# ─── MappingAgent 인스턴스 캐시 ───────────────────────────────────────────────
# (클래스명, org_id) → 인스턴스.  __init__의 O(n_rules) dict 조립 비용을
# 첫 요청 이후 완전히 제거한다.  쓰기는 락으로 보호, 읽기(캐시 히트)는 락 없이 빠르게.
_agent_instance_cache: dict[tuple[str, str], "BaseMappingAgent"] = {}
_agent_instance_lock = threading.Lock()


# ─── DB 룰 엔트리 ────────────────────────────────────────────────────────────
@dataclass
class _RuleEntry:
    """mapping_rules 테이블의 단일 행."""
    id: str
    source_key: str
    standard_name: str
    rule_type: str          # "PREFIX" | "EXACT" | "LAYER" | "BLOCK" | "ENTITY_TYPE"
    style_config: dict = field(default_factory=dict)
    standard_term_id: str = ""
    layer_role: str = ""    # "arch" | "mep" | "aux" | "" (pipe 도메인 전용)


# ─── UUID 검증 ────────────────────────────────────────────────────────────────
def _is_valid_uuid_str(s: str) -> bool:
    try:
        uuid.UUID(str(s).strip())
        return True
    except (ValueError, TypeError, AttributeError):
        return False


# ─── 싱글턴 동기 엔진 ─────────────────────────────────────────────────────────
# 모든 도메인이 하나의 엔진 풀을 공유한다 (pool_size=3, max_overflow=2).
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
                logging.info("[BaseMappingAgent] 싱글턴 동기 DB 엔진 초기화 완료 (pool_size=3)")
    return _sync_engine


# ─── lru_cache 기반 캐시 ──────────────────────────────────────────────────────
# 캐시 키: (domain, org_id) 쌍 — 4 도메인 × 100 org = maxsize=400
@lru_cache(maxsize=400)
def _fetch_rules_cached(domain: str, org_id: str) -> tuple:
    """
    (domain, org_id) 단위 DB 매핑 룰 조회 및 캐싱.
    domain: "pipe" | "elec" | "fire" | "arch"
    "pipe" 도메인일 때만 layer_role 컬럼을 SELECT 한다.
    """
    info = _fetch_rules_cached.cache_info()
    logging.info(
        "[BaseMappingAgent] 캐시 miss — DB 조회 (domain=%s org_id=%s hits=%d misses=%d)",
        domain, org_id, info.hits, info.misses,
    )
    try:
        from sqlalchemy import select
        from sqlalchemy.orm import Session
        from backend.models.schema import MappingRule, StandardTerm

        engine = _get_sync_engine()
        with Session(engine) as db:
            if domain == "pipe":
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
                    .where(MappingRule.domain == domain)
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
            else:
                stmt = (
                    select(
                        MappingRule.id,
                        MappingRule.source_key,
                        MappingRule.rule_type,
                        MappingRule.style_config,
                        MappingRule.standard_term_id,
                        StandardTerm.standard_name,
                    )
                    .join(StandardTerm, MappingRule.standard_term_id == StandardTerm.id)
                    .where(MappingRule.domain == domain)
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
                    )
                    for row in rows
                )
        logging.info(
            "[BaseMappingAgent] DB 조회 완료 — %d개 룰 (domain=%s org_id=%s)",
            len(rules), domain, org_id,
        )
        return rules
    except Exception as e:
        logging.warning("[BaseMappingAgent] DB 매핑 로드 실패, 기본값 사용: %s", e)
        return ()


def invalidate_mapping_cache(org_id: str | None = None) -> None:
    """전체 캐시 무효화 (lru_cache는 per-key 삭제 미지원)."""
    before = _fetch_rules_cached.cache_info()
    _fetch_rules_cached.cache_clear()
    logging.info(
        "[BaseMappingAgent] 매핑 캐시 전체 무효화 (org_id=%s) — hits=%d misses=%d size=%d",
        org_id or "ALL", before.hits, before.misses, before.currsize,
    )


def get_mapping_cache_stats() -> dict:
    info = _fetch_rules_cached.cache_info()
    total = info.hits + info.misses
    return {
        "hits": info.hits,
        "misses": info.misses,
        "hit_rate_pct": round(info.hits / total * 100, 1) if total else 0.0,
        "currsize": info.currsize,
        "maxsize": info.maxsize,
    }


# ─── 공통 상수 ────────────────────────────────────────────────────────────────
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

_EQUIPMENT_PREFIXES: set[str] = {"PMP", "HX", "STR"}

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
    r"Z_\w+|"
    r"AI_\w+|"
    r"\$\d+\$\w+|"
    r"\w+\$\d*\$\w+|"
    r"A-\w+|"
    r"S-\w+"
    r")$",
    re.IGNORECASE,
)


def _is_ignored_layer(name: str) -> bool:
    upper = name.upper()
    return upper in _IGNORE_LAYERS or bool(_IGNORE_LAYER_RE.match(upper))


# ─── 기반 매핑 에이전트 ───────────────────────────────────────────────────────
class BaseMappingAgent:
    """
    4개 도메인 공통 CAD 레이어·블록 매핑 에이전트.
    서브클래스에서 DOMAIN = "pipe" | "elec" | "fire" | "arch" 를 오버라이드한다.
    도메인별 추가 접두어 사전은 _get_domain_prefix_map()을 오버라이드하여 주입한다.
    """

    DOMAIN: str = ""

    def __init__(
        self,
        org_id: str | None = None,
        custom_term_map: dict[str, str] | None = None,
        db=None,
    ):
        oid = (org_id or "").strip()
        self._db_rules: list[_RuleEntry] = (
            self._get_rules(oid) if oid and _is_valid_uuid_str(oid) else []
        )

        self._exact_map:       dict[str, _RuleEntry] = {}
        self._prefix_map:      dict[str, _RuleEntry] = {}
        self._entity_type_map: dict[str, _RuleEntry] = {}

        for rule in self._db_rules:
            rt = (rule.rule_type or "PREFIX").upper()
            if rt in {"EXACT", "LAYER", "BLOCK"}:
                self._exact_map[rule.source_key] = rule
            elif rt == "ENTITY_TYPE":
                self._entity_type_map[rule.source_key.upper()] = rule
            else:
                self._prefix_map[rule.source_key.upper()] = rule

        db_prefix_terms = {k: v.standard_name for k, v in self._prefix_map.items()}
        domain_defaults = self._get_domain_prefix_map()
        self.term_map: dict[str, str] = {
            **_DEFAULT_PREFIX_MAP,
            **domain_defaults,
            **db_prefix_terms,
            **(custom_term_map or {}),
        }

        db_entity_terms = {k: v.standard_name for k, v in self._entity_type_map.items()}
        self.entity_type_map: dict[str, str] = {
            **_DEFAULT_ENTITY_TYPE_MAP,
            **db_entity_terms,
        }

    def _get_domain_prefix_map(self) -> dict[str, str]:
        """도메인별 추가 기본 접두어 사전. 서브클래스에서 오버라이드."""
        return {}

    @classmethod
    def _get_rules(cls, org_id: str) -> list[_RuleEntry]:
        return list(_fetch_rules_cached(cls.DOMAIN, org_id))

    def execute(self, layer_block_data: str | dict) -> dict:
        """
        layer_block_data: {"layers": [...], "blocks": [...], "entity_types": [...]}
        반환: {"term_map": {...}, "style_map": {...}, "entity_type_map": {...}, "unmapped": [...]}
        """
        try:
            data = (
                json.loads(layer_block_data)
                if isinstance(layer_block_data, str)
                else layer_block_data
            )
        except (json.JSONDecodeError, TypeError):
            return {"term_map": {}, "style_map": {}, "entity_type_map": {}, "unmapped": [], "error": "파싱 실패"}

        resolved: dict[str, str] = {}
        style_map: dict[str, dict] = {}
        unmapped: list[str] = []

        def _to_name(item) -> str:
            if isinstance(item, str):
                return item
            if isinstance(item, dict):
                return str(item.get("name") or item.get("layer_name") or item.get("block_name") or "")
            return str(item)

        raw_layers = data.get("layers", [])
        raw_blocks = data.get("blocks", [])
        if not raw_blocks:
            raw_blocks = [
                e.get("block_name") or e.get("name", "")
                for e in data.get("entities", [])
                if e.get("type") in ("INSERT", "BLOCK")
            ]
        all_names = {
            normalized_name
            for x in (raw_layers + raw_blocks)
            if x and (normalized_name := _to_name(x).strip().upper())
        }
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
            logging.info("[BaseMappingAgent] 보조 레이어 %d건 스킵: %s", len(skipped), skipped[:10])

        entity_resolved: dict[str, str] = {}
        for et in data.get("entity_types", []):
            et_upper = et.upper()
            label = self.entity_type_map.get(et_upper)
            if label:
                entity_resolved[et] = label

        return {"term_map": resolved, "style_map": style_map, "entity_type_map": entity_resolved, "unmapped": unmapped}

    @classmethod
    def get_instance(cls, org_id: str | None = None) -> "BaseMappingAgent":
        """
        (클래스, org_id) 단위로 인스턴스를 캐싱한다.
        첫 요청 이후에는 __init__ 비용(O(n_rules) dict 조립) 없이 즉시 반환.
        """
        key = (cls.__name__, (org_id or "").strip())
        cached = _agent_instance_cache.get(key)
        if cached is not None:
            return cached
        with _agent_instance_lock:
            # 락 획득 후 재확인 (double-checked locking)
            cached = _agent_instance_cache.get(key)
            if cached is None:
                cached = cls(org_id=org_id)
                _agent_instance_cache[key] = cached
                logging.info(
                    "[BaseMappingAgent] 인스턴스 캐시 저장 (cls=%s org_id=%s)",
                    cls.__name__, key[1] or "—",
                )
        return cached

    def _resolve(self, name: str) -> tuple[str | None, dict]:
        if name in self._exact_map:
            rule = self._exact_map[name]
            return rule.standard_name, rule.style_config

        match = _PREFIX_PATTERN.match(name)   # 모듈 레벨 컴파일 패턴 사용
        if not match:
            return None, {}

        prefix = match.group(1).upper()
        db_prefix_rule = self._prefix_map.get(prefix)
        term = db_prefix_rule.standard_name if db_prefix_rule else self.term_map.get(prefix)
        if not term:
            return None, {}

        style = db_prefix_rule.style_config if db_prefix_rule else {}
        size_match = _SIZE_PATTERN.search(name)   # 모듈 레벨 컴파일 패턴 사용
        if size_match:
            size = size_match.group(1)
            suffix = f" #{size}" if prefix in _EQUIPMENT_PREFIXES else f" {size}A"
            return f"{term}{suffix}", style

        return term, style
