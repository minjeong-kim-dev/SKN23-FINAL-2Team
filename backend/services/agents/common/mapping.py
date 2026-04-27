"""
File    : backend/services/agents/common/mapping.py
Author  : 송주엽
Create  : 2026-04-24
Modified: 2026-04-27 — 3단계 최적화 적용
    ① 사전 필터링  : DIMENSION·HATCH 등 비설비 엔티티와 치수·주석 전용 레이어 조기 제거
    ② 즉시 매핑   : _QUICK_EXACT_MAP 확장 사전으로 LLM 없이 L4·GAS·PB·V 등 즉시 처리
                    _collect_names() 분리 + set() 전역 중복 제거 확실화
    ③ LLM 병렬화  : execute_async()에서 미분류 항목을 배치(15건) + Semaphore(8)로 병렬 처리
                    프로세스 수명 내 LLM 결과 캐시로 동일 이름 재쿼리 완전 차단
Description : 4개 도메인(pipe/elec/fire/arch) 공통 CAD 레이어·블록 매핑 엔진.
              DB의 mapping_rules + standard_terms 테이블에서 org_id·domain별 룰을 로드하고
              lru_cache로 캐싱한다. 각 도메인 MappingAgent는 BaseMappingAgent를 상속하여
              DOMAIN 상수만 오버라이드하면 동일 로직을 재사용할 수 있다.
"""

from __future__ import annotations

import asyncio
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


# ════════════════════════════════════════════════════════════════════════════════
# [최적화 ①] 사전 필터링 상수
# ════════════════════════════════════════════════════════════════════════════════

# 설비와 무관한 CAD 엔티티 타입 — entities 수집 단계에서 즉시 제거
_SKIP_ENTITY_TYPES: frozenset[str] = frozenset({
    "DIMENSION",        # 치수선
    "HATCH",            # 해치/패턴
    "VIEWPORT",         # 뷰포트
    "OLE2FRAME",        # OLE 객체
    "WIPEOUT",          # 마스킹
    "IMAGE",            # 래스터 이미지
    "UNDERLAY",         # PDF/DGN 언더레이
    "RTEXT",            # 참조 텍스트
    "MLEADER",          # 다중 지시선
    "LEADER",           # 지시선
    "MTEXT",            # 다중행 텍스트 (주석)
    "TEXT",             # 단일행 텍스트 (주석)
    "ACAD_PROXY_ENTITY",
})

# 치수·주석·도면테두리 전용 레이어명 패턴 — 이름만으로 즉시 제거 가능한 케이스
# _IGNORE_LAYERS/RE의 이중 방어선(조기 필터)으로 동작한다.
_DIM_LAYER_PRE_RE = re.compile(
    r"^(?:"
    r"DIM(?:S|ENSION)?|"        # DIM, DIMS, DIMENSION
    r"ANNO(?:TATION)?|"         # ANNO, ANNOTATION
    r"TXT[-_]|TEXT[-_]|"        # TXT-*, TEXT-* (접두어)
    r"TITLE(?:BLOCK)?|"         # TITLE, TITLEBLOCK
    r"(?:FRAME|BORDER)(?:[-_].*)?|"  # FRAME, BORDER 및 FRAME-*, BORDER-*
    r"GRID(?:[-_].*)?|"         # GRID, GRID-*
    r"VIEWPORT|VPORT|"          # 뷰포트
    r"XREF(?:[-_].*)?|"         # XREF, XREF-*
    r"(?:NOTE|NOTES?)(?:[-_].*)?|"   # NOTE, NOTES, NOTE-*
    r"LABEL(?:[-_].*)?|"        # LABEL, LABEL-*
    r"(?:SECTION|DETAIL)(?:[-_].*)?|"
    r"DEFPOINTS|"
    r"HAT(?:CH)?|"              # HAT, HATCH
    r"(?:CENTER|CENTRE|CEN)(?:[-_].*)?"   # CENTER, CEN 계열
    r")$",
    re.IGNORECASE,
)


# ════════════════════════════════════════════════════════════════════════════════
# [최적화 ②] 즉시 매핑 확장 사전 (_QUICK_EXACT_MAP)
# ════════════════════════════════════════════════════════════════════════════════
# DB 룰 또는 _DEFAULT_PREFIX_MAP 히트 이전에 완전 일치(O(1) dict 조회)로 먼저 처리.
# 자주 쓰이는 CAD 레이어/블록 약어를 최대한 포함하여 LLM 폴백 빈도를 최소화한다.
# 이 사전은 BaseMappingAgent.term_map 에 가장 먼저 병합되므로 DB 룰·커스텀 사전이
# 동일 키를 가지면 덮어쓴다(우선순위: 커스텀 > DB > 도메인 기본 > 아래 사전).

_QUICK_EXACT_MAP: dict[str, str] = {
    # ── 배관 레이어 번호 (Lx 계열) ───────────────────────────────────────────
    "L1":  "배관-1",    "L2":  "배관-2",    "L3":  "배관-3",
    "L4":  "배관-4",    "L5":  "배관-5",    "L6":  "배관-6",
    "L7":  "배관-7",    "L8":  "배관-8",    "L9":  "배관-9",
    "L10": "배관-10",   "L11": "배관-11",   "L12": "배관-12",

    # ── 유체 종류 레이어 ──────────────────────────────────────────────────────
    "GAS":   "가스배관",     "GASL":  "가스배관",   "GAS-L": "가스배관",
    "CW":    "냉수배관",     "CWR":   "냉수환수",   "CWS":   "냉수공급",
    "HW":    "온수배관",     "HWR":   "온수환수",   "HWS":   "온수공급",
    "CHW":   "냉온수배관",   "CHWR":  "냉온수환수", "CHWS":  "냉온수공급",
    "SWR":   "오수배관",     "WWW":   "폐수배관",   "WW":    "폐수배관",
    "DW":    "음용수배관",   "DWG":   "음용수배관",
    "FW":    "소방수배관",   "FP-P":  "소방배관",
    "SW":    "스팀배관",     "CND":   "응축수배관",
    "OIL":   "오일배관",     "FUEL":  "연료배관",
    "RW":    "환기배관",     "EXH":   "배기배관",
    "SA":    "급기덕트",     "RA":    "환기덕트",
    "OA":    "외기덕트",     "EA":    "배기덕트",
    "REF":   "냉매배관",     "REFR":  "냉매배관",

    # ── 밸브·장비 단일 약어 ───────────────────────────────────────────────────
    "V":    "밸브",          "VLV":  "밸브",
    "P":    "펌프",
    "PB":   "풀박스",
    "TK":   "탱크",          "TNK":  "탱크",
    "EQ":   "장비",          "MCH":  "기계",
    "AG":   "에어게이지",    "FT":   "유량계",

    # ── 전기 레이어 약어 ──────────────────────────────────────────────────────
    "EL":    "전기배선",     "ELEC":  "전기설비",
    "LT":    "조명",         "LTG":   "조명설비",
    "PWR":   "전원배선",     "PWR-L": "전원배선",
    "GRD":   "접지",         "GND":   "접지",
    "ELP":   "전기배관",     "ELW":   "전기배선",
    "LP":    "조명전원",

    # ── 공조·기계 ─────────────────────────────────────────────────────────────
    "AC":    "공조설비",     "AHU":   "공기조화기",
    "FCU":   "팬코일유닛",   "HVAC":  "공조설비",
    "MECH":  "기계설비",     "MEP":   "기계전기배관",
    "VAV":   "가변풍량장치",

    # ── 소방 레이어 약어 ──────────────────────────────────────────────────────
    "FA":    "화재경보",     "FA-L":  "화재경보배선",
    "FS":    "소방설비",     "SP":    "스프링클러",
    "SPK":   "스프링클러헤드",
    "FD":    "방화댐퍼",     "SD":    "연기댐퍼",

    # ── 건축 레이어 약어 ──────────────────────────────────────────────────────
    "WL":   "벽체",          "COL":  "기둥",
    "BM":   "보",            "SLB":  "슬래브",
    "FND":  "기초",

    # ── 기타 시스템 ───────────────────────────────────────────────────────────
    "SITE":  "부지",         "PLOT":  "부지경계",
}

# ── 기존 기본 상수 ─────────────────────────────────────────────────────────────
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


# ── 이름 추출 헬퍼 ────────────────────────────────────────────────────────────
def _to_name(item: Any) -> str:
    """레이어·블록 항목에서 이름 문자열을 추출한다."""
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        return str(item.get("name") or item.get("layer_name") or item.get("block_name") or "")
    return str(item)


# ════════════════════════════════════════════════════════════════════════════════
# [최적화 ③] LLM 배치 병렬 폴백
# ════════════════════════════════════════════════════════════════════════════════

_LLM_BATCH_SIZE = 15   # 한 번의 LLM 호출로 처리하는 최대 이름 수

# asyncio.Semaphore는 이벤트루프 생성 이후에 만들어야 하므로 지연 초기화
_llm_sem: asyncio.Semaphore | None = None
_llm_sem_lock = threading.Lock()


def _get_llm_sem() -> asyncio.Semaphore:
    """동시 LLM 요청 수 상한 Semaphore(8)를 지연 초기화하여 반환."""
    global _llm_sem
    if _llm_sem is None:
        with _llm_sem_lock:
            if _llm_sem is None:
                _llm_sem = asyncio.Semaphore(8)
    return _llm_sem


# 프로세스 수명 내 LLM 분류 결과 캐시 — 동일 이름 재쿼리 완전 차단
# 값이 None이면 "LLM에 물었으나 매핑 불가"로 확정된 것 (재쿼리 방지)
_llm_result_cache: dict[str, str | None] = {}


async def _classify_batch_with_llm(names: list[str], domain: str) -> dict[str, str | None]:
    """
    미분류 이름 목록을 한 번의 LLM 호출로 배치 분류한다.
    반환: {이름: 표준명} — 매핑 불가면 None
    """
    from backend.services import llm_service

    domain_hint = {
        "pipe": "배관/플랜트",
        "elec": "전기",
        "fire": "소방",
        "arch": "건축",
    }.get(domain, "건설")

    items_str = "\n".join(f"- {n}" for n in names)
    system_prompt = (
        "당신은 CAD 도면 레이어·블록 명칭을 한국어 표준 설비명으로 변환하는 분류기입니다.\n"
        "오직 JSON만 반환하고, 설명·부가 텍스트는 절대 포함하지 마십시오."
    )
    user_prompt = (
        f"다음은 CAD 도면의 {domain_hint} 설비 레이어·블록 명칭 목록입니다.\n"
        f"각 항목을 한국어 표준 설비명으로 변환하거나,\n"
        f"설비와 완전히 무관한 항목(치수선, 해치, 주석, 도면 테두리 등)은 null을 반환하세요.\n\n"
        f"명칭 목록:\n{items_str}\n\n"
        f'반드시 아래 JSON 형식으로만 응답하세요 (results 키 필수):\n'
        f'{{"results": {{"원래명칭": "표준명 또는 null"}}}}'
    )

    try:
        raw = await llm_service.generate_answer(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user",   "content": user_prompt},
            ],
            temperature=0.0,
            response_format={"type": "json_object"},
        )
        mapping: dict = {}
        if isinstance(raw, dict):
            mapping = raw.get("results", {})
        elif isinstance(raw, str):
            d = json.loads(raw)
            mapping = d.get("results", {})

        out: dict[str, str | None] = {}
        for n in names:
            val = mapping.get(n)
            # "null", "None", "" 문자열도 None으로 정규화
            if val and str(val).strip() not in {"", "null", "None"}:
                out[n] = str(val).strip()
            else:
                out[n] = None
        return out

    except Exception as exc:
        logging.warning("[BaseMappingAgent] LLM 배치 분류 실패 (%d건): %s", len(names), exc)
        return {n: None for n in names}


# ════════════════════════════════════════════════════════════════════════════════
# 기반 매핑 에이전트
# ════════════════════════════════════════════════════════════════════════════════
class BaseMappingAgent:
    """
    4개 도메인 공통 CAD 레이어·블록 매핑 에이전트.
    서브클래스에서 DOMAIN = "pipe" | "elec" | "fire" | "arch" 를 오버라이드한다.
    도메인별 추가 접두어 사전은 _get_domain_prefix_map()을 오버라이드하여 주입한다.

    사용법:
        동기 (rule-based only):  agent.execute(data)
        비동기 (+ LLM 폴백):     await agent.execute_async(data)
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

        # 우선순위: 커스텀 > DB 룰 > 도메인 기본 > DEFAULT_PREFIX > QUICK_EXACT(기본값)
        self.term_map: dict[str, str] = {
            **_QUICK_EXACT_MAP,          # [최적화 ②] 즉시 매핑 사전 (기본값으로 먼저 적재)
            **_DEFAULT_PREFIX_MAP,
            **domain_defaults,
            **db_prefix_terms,
            **(custom_term_map or {}),   # 사용자 커스텀이 항상 최우선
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

    # ── [최적화 ①] 이름 수집 + 비설비 엔티티 사전 필터링 ─────────────────────
    @staticmethod
    def _collect_names(data: dict) -> set[str]:
        """
        도면 데이터에서 레이어·블록 이름을 수집하고 전처리한다.

        [최적화 ①] 적용 사항:
        - DIMENSION, HATCH 등 _SKIP_ENTITY_TYPES에 속하는 엔티티의 블록명 제외
        - _DIM_LAYER_PRE_RE 패턴 레이어는 조기 제거 (set 진입 전)
        - set()으로 전역 중복 제거 (같은 이름이 여러 엔티티에 걸쳐 나타나도 1회만 처리)
        """
        raw_layers: list = data.get("layers", [])
        raw_blocks: list = data.get("blocks", [])

        # entities 목록에서 블록명 추출 — 비설비 타입은 이 단계에서 완전 제거
        if not raw_blocks:
            raw_blocks = [
                e.get("block_name") or e.get("name", "")
                for e in data.get("entities", [])
                if e.get("type", "").upper() not in _SKIP_ENTITY_TYPES
                and (e.get("block_name") or e.get("name", ""))
            ]

        all_names: set[str] = set()

        # 레이어 목록 처리 — 치수·주석 전용 레이어는 조기 제거
        for x in raw_layers:
            name = _to_name(x).strip()
            if not name:
                continue
            if _DIM_LAYER_PRE_RE.match(name):   # 조기 필터: 치수·주석 전용 레이어
                continue
            all_names.add(name.upper())

        # 블록 목록 처리
        for x in raw_blocks:
            name = _to_name(x).strip()
            if name:
                all_names.add(name.upper())

        return all_names

    def execute(self, layer_block_data: str | dict) -> dict:
        """
        동기 rule-based 매핑.
        미분류 항목은 unmapped 리스트에 남긴다. LLM 폴백이 필요하면 execute_async()를 사용한다.

        반환: {"term_map": {}, "style_map": {}, "entity_type_map": {}, "unmapped": []}
        """
        try:
            data = (
                json.loads(layer_block_data)
                if isinstance(layer_block_data, str)
                else layer_block_data
            )
        except (json.JSONDecodeError, TypeError):
            return {"term_map": {}, "style_map": {}, "entity_type_map": {}, "unmapped": [], "error": "파싱 실패"}

        # [최적화 ①②] 이름 수집 + 비설비 필터링 + 중복 제거
        all_names = self._collect_names(data)

        resolved: dict[str, str] = {}
        style_map: dict[str, dict] = {}
        unmapped: list[str] = []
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

        return {
            "term_map":        resolved,
            "style_map":       style_map,
            "entity_type_map": entity_resolved,
            "unmapped":        unmapped,
        }

    async def execute_async(self, layer_block_data: str | dict) -> dict:
        """
        [최적화 ③] 동기 rule-based 매핑 이후 미분류 항목을 LLM 배치 병렬 폴백으로 처리.

        동작 흐름:
        1. execute()로 rule-based 매핑 (동기, 즉시)
        2. unmapped가 없으면 즉시 반환
        3. 프로세스 수명 내 LLM 캐시(_llm_result_cache) 히트 먼저 소진
        4. 남은 항목을 _LLM_BATCH_SIZE(15)씩 배치 분할
        5. asyncio.gather + Semaphore(8)로 배치를 병렬 처리
        6. LLM 결과를 캐시에 저장하고 term_map에 병합
        """
        result = self.execute(layer_block_data)
        unmapped: list[str] = result.get("unmapped", [])
        if not unmapped:
            return result

        # ── 캐시 히트 먼저 처리 (LLM 호출 없이 즉시 분류) ────────────────────
        to_query: list[str] = []
        cache = _llm_result_cache          # 모듈 레벨 dict — CPython GIL 보호
        for name in unmapped:
            if name in cache:
                val = cache[name]
                if val is not None:        # 이전 LLM 호출에서 분류 성공
                    result["term_map"][name] = val
                # val이 None이면 분류 불가 확정 → still_unmapped에 남음
            else:
                to_query.append(name)

        still_unmapped: list[str] = [n for n in unmapped if n not in result["term_map"]]

        if not to_query:
            result["unmapped"] = still_unmapped
            return result

        # ── 배치 분할 후 병렬 LLM 호출 ───────────────────────────────────────
        batches = [
            to_query[i : i + _LLM_BATCH_SIZE]
            for i in range(0, len(to_query), _LLM_BATCH_SIZE)
        ]
        sem = _get_llm_sem()

        async def _run_batch(batch: list[str]) -> dict[str, str | None]:
            async with sem:
                return await _classify_batch_with_llm(batch, self.DOMAIN)

        batch_results = await asyncio.gather(
            *(_run_batch(b) for b in batches),
            return_exceptions=True,
        )

        llm_resolved: dict[str, str] = {}
        for batch, res in zip(batches, batch_results):
            if isinstance(res, Exception):
                logging.warning("[BaseMappingAgent] 배치 LLM 오류: %s", res)
                # 오류 배치는 캐시하지 않고 still_unmapped에 잔존
                continue
            for name in batch:
                val = res.get(name)
                cache[name] = val          # None도 캐시 — 재쿼리 방지
                if val is not None:
                    llm_resolved[name] = val

        result["term_map"].update(llm_resolved)
        result["unmapped"] = [n for n in still_unmapped if n not in llm_resolved]

        if llm_resolved or len(result["unmapped"]) < len(unmapped):
            logging.info(
                "[BaseMappingAgent] LLM 폴백 완료 — 신규 분류 %d건, 미분류 잔존 %d건 "
                "(배치 %d개 병렬, 캐시 %d건)",
                len(llm_resolved),
                len(result["unmapped"]),
                len(batches),
                len(unmapped) - len(to_query),   # 캐시 히트 수
            )
        return result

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
        """
        단일 이름을 표준명으로 변환한다.
        우선순위: DB EXACT → term_map 완전 일치 → 접두어 prefix 매핑
        """
        # 1. DB 완전 일치 (가장 높은 신뢰도)
        if name in self._exact_map:
            rule = self._exact_map[name]
            return rule.standard_name, rule.style_config

        # 2. term_map 완전 일치 — QUICK_EXACT_MAP + DEFAULT_PREFIX + DB prefix 통합 조회
        #    L4, GAS, PB, V 등 단일 약어가 여기서 O(1)로 처리된다.
        quick = self.term_map.get(name)
        if quick:
            return quick, {}

        # 3. 접두어 기반 매핑 (접두어 + 숫자 suffix 조합)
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
