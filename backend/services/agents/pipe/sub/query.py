"""
File    : backend/services/agents/piping/sub/query.py
Author  : 송주엽
Date    : 2026-04-14
Description : 배관 시방서 하이브리드 RAG (Dense + Sparse RRF + Qwen3-Reranker)
              vector_service의 with_rerank 검색을 통해 대화·시방 질의에 응답합니다.

Modification History :
    - 2026-04-09 (송주엽) : 초기 작성 (BGEM3FlagModel 직접 사용, raw psycopg2)
    - 2026-04-14 (송주엽) : vector_service 기반으로 리팩터링 (SQLAlchemy Session, RRF Hybrid RAG)
    - 2026-04-24 : 목차(표) 청크 휴리스틱 제외 — 키워드만 많고 본문이 없는 RAG 상위 완화
    - 2026-04-24 : 대화 RAG에 hybrid_search_*_with_rerank 적용 (RRF → Qwen3 리랭크)
"""

import logging
import re
import unicodedata

from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import settings

logger = logging.getLogger(__name__)

_TOC_KO = re.compile(
    r"(?:목차|차례|장\s*제목|편\s*제목|CONTENTS)",
    re.IGNORECASE,
)
_EXPLICIT_TOC_RE = re.compile(
    r"(?:목차|차례|CONTENTS|TABLE\s+OF\s+CONTENTS)",
    re.IGNORECASE,
)
_SECTION_REF_RE = re.compile(r"^[§\s\|]*\d+(?:\.\d+){1,3}")
_TOC_CHUNK_TYPES = frozenset({"toc", "table_of_contents", "contents", "목차", "차례"})
_TOC_EARLY_CHUNK_INDEX = 5

# ── 표지/헤더(cover) 청크 감지 ─────────────────────────────────────────────────
# 실제 DB 에는 chunk_type='text' 로 들어간 표지/머리말 청크가 있다.
# (예: "KCS 32 10 10 : 2024  전기설비공사 일반사항  2024년 8월 22일 개정  http://...")
# 이런 청크는 본문 규정 검색 결과로 노출되면 안 되지만 TOC 도 아니므로
# 별도 down-ranking 으로 정렬에서 뒤로 밀어둔다(완전 제외하지 않아 doc_name 컨텍스트 보존).
_UNIDENTIFIED_SECTION_TOKENS = frozenset({"섹션 미확인", "section unknown", "unknown", "n/a", "-", ""})
_COVER_METADATA_RE = re.compile(
    r"(?:KCS|KDS|KS\s*[A-Z]|개정|제정|발행|시행일|판|version|edition|"
    r"http[s]?://|www\.|@kcsc|kcsc\.re\.kr)",
    re.IGNORECASE,
)
_COVER_CONTENT_MAX_CHARS = 200
_COVER_PENALTY = 200.0


def _section_id_indicates_unidentified(section_id: object) -> bool:
    if section_id is None:
        return True
    text = str(section_id).strip().lower()
    return text in _UNIDENTIFIED_SECTION_TOKENS or "미확인" in text


def _is_cover_or_header_chunk(row: object) -> bool:
    """표지/머리말 / 발행 메타 청크를 휴리스틱으로 감지합니다.

    감지 신호 (모두 만족할 때 True):
      - chunk_index 가 매우 앞부분(``_TOC_EARLY_CHUNK_INDEX`` 이하)
      - section_id 가 미확인/sentinel
      - 본문이 짧고(<= 200 chars) 발행/표지 메타 키워드 포함
    """
    chunk_index = getattr(row, "chunk_index", None)
    if not isinstance(chunk_index, int) or chunk_index > _TOC_EARLY_CHUNK_INDEX:
        return False
    if not _section_id_indicates_unidentified(getattr(row, "section_id", None)):
        return False
    text = (getattr(row, "content", None) or "").strip()
    if len(text) > _COVER_CONTENT_MAX_CHARS:
        return False
    return bool(_COVER_METADATA_RE.search(text))
_TABLE_QUERY_RE = re.compile(
    r"(?:표|별표|테이블|일람표|기준표|규격표|치수표|재료표|"
    r"관경|구경|호칭|두께|스케줄|SCH|압력|온도|유량|"
    r"지지간격|행거|서포트|보온|단열|밸브|플랜지|"
    r"table|schedule|chart)",
    re.IGNORECASE,
)
_DOC_LOOKUP_QUERY_RE = re.compile(
    r"(?:문서|시방서|기준|규정|조항|절|항|본문|원문|찾|검색|"
    r"KCS|KDS|KS|section|clause|spec)",
    re.IGNORECASE,
)
_TABLE_CHUNK_TYPES = {
    "table",
    "markdown_table",
    "spec_table",
    "table_row",
    "표",
    "별표",
}
_INSTALL_SPEC_QUERY_RE = re.compile(
    r"(?:KCS|KDS|설치|시공|공사|기준|법규|검사|검토|설비)",
    re.IGNORECASE,
)
_MATERIAL_STANDARD_QUERY_RE = re.compile(
    r"(?:KS\s*[BD]|KSB|KSD|규격|치수|허용차|플랜지|탄소강관|강관)",
    re.IGNORECASE,
)
_DRAIN_QUERY_RE = re.compile(r"배수|오수|통기|위생|DRAIN|SANIT|SEWER|VENT", re.IGNORECASE)
_DRAIN_DOC_RE = re.compile(r"배수통기|오수|통기|DRAIN|SANIT|SEWER|VENT", re.IGNORECASE)
_GAS_QUERY_RE = re.compile(r"가스|KGS|GAS|LPG|LNG", re.IGNORECASE)
_GAS_DOC_RE = re.compile(r"도시가스|액화석유가스|가스|GAS|LPG|LNG", re.IGNORECASE)
_INSULATION_QUERY_RE = re.compile(r"보온|단열|INSULATION", re.IGNORECASE)
_INSULATION_DOC_RE = re.compile(r"보온|단열|INSULATION", re.IGNORECASE)
_WATER_QUERY_RE = re.compile(r"급수|급탕|냉수|온수|WATER|CWS|HWS", re.IGNORECASE)
_WATER_DOC_RE = re.compile(r"급수|급탕|WATER", re.IGNORECASE)


def _nfc(value: object) -> str:
    return unicodedata.normalize("NFC", str(value or ""))


def _is_table_lookup_query(query: str) -> bool:
    return bool(_TABLE_QUERY_RE.search(query or ""))


def _is_doc_lookup_query(query: str) -> bool:
    return bool(_DOC_LOOKUP_QUERY_RE.search(query or ""))


def _is_table_like_chunk(row: object) -> bool:
    ct = str(getattr(row, "chunk_type", None) or getattr(row, "category", None) or "").lower()
    if ct in _TABLE_CHUNK_TYPES:
        return True
    section = str(getattr(row, "section_id", None) or "")
    if re.search(r"(?:^|\s)(?:표|별표)\s*\d", section, re.IGNORECASE):
        return True
    text = (getattr(row, "content", None) or "").strip()
    if text.count("|") >= 6:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        table_lines = sum(1 for ln in lines if ln.count("|") >= 2)
        if table_lines >= 2:
            return True
    if text.count("\\") >= 6:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        table_lines = sum(1 for ln in lines if ln.count("\\") >= 2)
        if table_lines >= 2:
            return True
    return False


def _clean_lookup_query(query: str) -> str:
    q = (query or "").strip()
    if not q:
        return ""
    for token in (
        "찾아줘",
        "찾아",
        "검색해줘",
        "검색",
        "알려줘",
        "보여줘",
        "정리해줘",
        "요약해줘",
        "해주세요",
        "해줘",
        "주세요",
    ):
        q = q.replace(token, " ")
    q = re.sub(r"\s+", " ", q).strip()
    return q


def _lexical_supplement_queries(query: str) -> list[str]:
    """표/원문 찾기 질의에서 exact lexical recall을 보강할 보조 query 목록."""
    queries = [query]
    cleaned = _clean_lookup_query(query)
    if cleaned and cleaned != query:
        queries.append(cleaned)
    if _is_table_lookup_query(query):
        queries.append(f"{cleaned or query} 표 별표 일람표 기준표")
    seen: set[str] = set()
    out: list[str] = []
    for q in queries:
        q = q.strip()
        if q and q not in seen:
            seen.add(q)
            out.append(q)
    return out[:3]


def _query_terms(query: str) -> list[str]:
    raw = re.findall(r"[가-힣A-Za-z0-9][가-힣A-Za-z0-9\-/\.]{1,}", query or "")
    stop = {
        "찾아줘",
        "찾아",
        "검색",
        "알려줘",
        "보여줘",
        "정리",
        "요약",
        "기준",
        "관련",
        "문서",
        "시방서",
    }
    out: list[str] = []
    for term in raw:
        t = term.strip()
        if len(t) < 2 or t in stop:
            continue
        out.append(t)
    return out[:12]


def _candidate_rank_score(query: str, row: object, base_rank: int) -> float:
    query_nfc = _nfc(query)
    text = _nfc(getattr(row, "content", None))
    section = _nfc(getattr(row, "section_id", None))
    doc_name = _nfc(getattr(row, "doc_name", None))
    category = _nfc(getattr(row, "category", None)).upper()
    haystack = f"{doc_name}\n{section}\n{text}".lower()
    score = 1000.0 - float(base_rank)
    terms = _query_terms(query_nfc)
    if terms:
        score += sum(12.0 for term in terms if term.lower() in haystack)
    if _is_table_lookup_query(query_nfc) and _is_table_like_chunk(row):
        score += 90.0
    if _is_doc_lookup_query(query_nfc) and (section or doc_name):
        score += 25.0
    if _INSTALL_SPEC_QUERY_RE.search(query_nfc) and not _MATERIAL_STANDARD_QUERY_RE.search(query_nfc):
        if category in {"KCS", "KDS", "법령"}:
            score += 80.0
        elif category in {"KSB", "KSD"}:
            score -= 140.0
    if _DRAIN_QUERY_RE.search(query_nfc):
        if _DRAIN_DOC_RE.search(doc_name):
            score += 260.0
        elif _WATER_DOC_RE.search(doc_name):
            score -= 90.0
    if _GAS_QUERY_RE.search(query_nfc):
        if _GAS_DOC_RE.search(doc_name):
            score += 260.0
        elif (
            _WATER_DOC_RE.search(doc_name)
            or _INSULATION_DOC_RE.search(doc_name)
            or _DRAIN_DOC_RE.search(doc_name)
        ):
            score -= 90.0
    if _INSULATION_QUERY_RE.search(query_nfc):
        if _INSULATION_DOC_RE.search(doc_name):
            score += 280.0
        elif category in {"KSB", "KSD"} and _INSTALL_SPEC_QUERY_RE.search(query_nfc):
            score -= 120.0
    if _WATER_QUERY_RE.search(query_nfc) and not _DRAIN_QUERY_RE.search(query_nfc):
        if _WATER_DOC_RE.search(doc_name):
            score += 180.0
    if _EXPLICIT_TOC_RE.search(text) and not re.search(r"(?:목차|contents)", query_nfc, re.IGNORECASE):
        score -= 120.0
    # 표지/머리말 청크는 doc_name 메타데이터가 우선이고 본문 근거로 부적합하므로 강한 페널티.
    if _is_cover_or_header_chunk(row):
        score -= _COVER_PENALTY
    return score


def _dedupe_and_rank(query: str, rows: list, *, limit: int) -> list:
    seen = set()
    ranked: list[tuple[float, int, object]] = []
    for idx, c in enumerate(rows):
        doc_id = getattr(c, "document_id", None) or getattr(c, "temp_document_id", None)
        key = (doc_id, getattr(c, "chunk_index", None), getattr(c, "section_id", None))
        if key in seen:
            continue
        seen.add(key)
        ranked.append((_candidate_rank_score(query, c, idx), idx, c))
    ranked.sort(key=lambda item: (item[0], -item[1]), reverse=True)
    return [c for _, _, c in ranked[:limit]]


def _is_probably_toc_only_chunk(row: object) -> bool:
    """시방서 앞부의 목차 청크를 추정합니다.

    DB 신호 우선 사용:
      - ``chunk_type``/``category`` 가 명시적으로 TOC: 즉시 True
      - ``category == 'dictionary'``: 용어집은 본문이므로 보존
      - ``chunk_index <= _TOC_EARLY_CHUNK_INDEX``: 시방서 앞부 보조 지표

    DB 가 페이지 번호를 보관하지 않으므로 페이지 패턴은 사용하지 않고, 명시적
    TOC 마커(``목차/CONTENTS``) 또는 충분한 섹션 번호 밀집도가 있어야만 본문
    우선순위에서 제외합니다. 본문 표(자재/규격/일람표)는 명시 TOC 마커가
    없으면 모두 보존되도록 보호 분기를 둡니다.
    """
    chunk_type = str(getattr(row, "chunk_type", None) or "").lower()
    if chunk_type in _TOC_CHUNK_TYPES:
        return True

    category = str(getattr(row, "category", None) or "").lower()
    if category == "dictionary":
        return False
    if category in _TOC_CHUNK_TYPES:
        return True

    text = (getattr(row, "content", None) or "").strip()
    if len(text) < 30:
        return False

    has_explicit = bool(_EXPLICIT_TOC_RE.search(text))

    chunk_index = getattr(row, "chunk_index", None)
    early_chunk = isinstance(chunk_index, int) and chunk_index <= _TOC_EARLY_CHUNK_INDEX

    if _is_table_like_chunk(row) and not has_explicit:
        # 본문 표(자재/규격/일람표 등)는 보존
        return False

    if (text.count("|") + text.count("\\")) < 10:
        return False

    if "\n" not in text and "|" in text:
        if has_explicit and re.search(r"\d+\.\d+", text):
            return True

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return False
    tlike = sum(1 for ln in lines if ln.count("|") >= 2 or ln.count("\\") >= 2)
    if tlike < max(3, int(len(lines) * 0.5)):
        return False

    long_prose = sum(
        1 for ln in lines
        if len(ln) > 140 and ln.count("|") < 2 and ln.count("\\") < 2
    )
    if long_prose > 0:
        return False

    if has_explicit:
        return True

    section_ref_lines = sum(1 for ln in lines if _SECTION_REF_RE.match(ln))
    if section_ref_lines >= max(3, int(len(lines) * 0.4)) and (early_chunk or _TOC_KO.search(text)):
        return True
    return False


class QueryAgent:
    def __init__(self, db: AsyncSession):
        self.db = db

    # document_chunks.domain 값 (S3 standards/pipe/... 와 정합)
    PIPING_DOMAINS = ("pipe",)

    async def execute(
        self,
        query: str,
        spec_guid: str | None = None,
        org_id: str | None = None,
        domain: str = "pipe",
        limit: int = 5,
        permanent_category: str | None = None,
    ) -> list[dict]:
        """
        배관 시방서를 하이브리드 RAG(Dense + Sparse RRF + Qwen3-Reranker)로 검색합니다.

        - 항상 영구 시방서(국가 표준/관리자 업로드)를 먼저 검색
        - spec_guid + org_id 제공 시: 임시 시방서(사용자 업로드)를 추가 검색하여 뒤에 병합
        - 각 소스 내부는 RRF → 리랭크, 두 소스 간 교차 재정렬은 하지 않음 (영구 → 임시 순서)
        """
        # Keep vector-service initialization out of import time. This makes pipe
        # workflow debugging/import tests avoid SSH/DB side effects until RAG runs.
        from backend.services import vector_service

        results: list[dict] = []

        # final_limit 에 비례한 prefetch — 작은 limit 에 과도한 prefetch 가 가지 않도록 조정.
        # multiplier 는 '리랭커가 의미 있는 후보를 받아내려면 final 의 약 4배가 필요'라는
        # 경험치를 따른다(min 12, max RAG_QUERY_PREFETCH_CAP).
        prefetch = max(12, min(settings.RAG_QUERY_PREFETCH_CAP, limit * 4))
        rrf_limit = max(20, min(48, prefetch))

        # 1. 영구 시방서 검색 — document_chunks.domain=pipe (및 선택적 category)
        # spec_guid 는 temp_documents 쪽 ID이므로 영구 청크 검색의 document_id 로 쓰지 않음
        # (AsyncSession은 동시 쿼리 불가 — asyncio.gather 사용 불가)
        search_domains = self.PIPING_DOMAINS if domain in ("pipe", "pipe") else (domain,)
        perm_chunks_all: list = []
        for d in search_domains:
            chunks = await vector_service.hybrid_search_permanent_chunks_with_rerank(
                self.db,
                query,
                document_id=None,
                domain=d,
                category=permanent_category,
                rrf_limit=rrf_limit,
                final_limit=prefetch,
            )
            perm_chunks_all.extend(chunks)
        if _is_table_lookup_query(query) or _is_doc_lookup_query(query):
            for q in _lexical_supplement_queries(query):
                for d in search_domains:
                    extra = await vector_service.search_permanent_chunks_lexical(
                        self.db,
                        q,
                        document_id=None,
                        domain=d,
                        category=permanent_category,
                        limit=prefetch,
                    )
                    perm_chunks_all.extend(extra)

        perm_chunks = _dedupe_and_rank(query, perm_chunks_all, limit=prefetch)
        if settings.RAG_FILTER_TOC_HEURISTIC:
            before = len(perm_chunks)
            perm_chunks = [c for c in perm_chunks if not _is_probably_toc_only_chunk(c)]
            dropped = before - len(perm_chunks)
            if dropped:
                logger.debug(
                    "[QueryAgent] 목차 추정 청크 제외 %d건 (잔여 후보 %d)",
                    dropped,
                    len(perm_chunks),
                )
        perm_chunks = perm_chunks[:limit]
        for chunk in perm_chunks:
            results.append({
                "source": "permanent",
                "id": chunk.id,
                "document_id": chunk.document_id,
                "chunk_index": chunk.chunk_index,
                "content": chunk.content,
                "domain": chunk.domain,
                "category": chunk.category,
                "doc_name": chunk.doc_name,
                "section_id": chunk.section_id,
                "chunk_type": getattr(chunk, "chunk_type", None),
            })

        # 2. 임시 시방서 검색 (사용자 업로드 시방서가 있을 경우)
        if spec_guid and org_id:
            temp_chunks = await vector_service.hybrid_search_temp_chunks_with_rerank(
                self.db,
                query,
                spec_guid=spec_guid,
                org_id=org_id,
                rrf_limit=rrf_limit,
                final_limit=prefetch,
            )
            if settings.RAG_FILTER_TOC_HEURISTIC:
                temp_chunks = [c for c in temp_chunks if not _is_probably_toc_only_chunk(c)]
            if _is_table_lookup_query(query) or _is_doc_lookup_query(query):
                for q in _lexical_supplement_queries(query):
                    extra = await vector_service.search_temp_chunks_lexical(
                        self.db,
                        q,
                        spec_guid=spec_guid,
                        org_id=org_id,
                        limit=prefetch,
                    )
                    temp_chunks.extend(extra)
                temp_chunks = _dedupe_and_rank(query, temp_chunks, limit=prefetch)
                if settings.RAG_FILTER_TOC_HEURISTIC:
                    temp_chunks = [c for c in temp_chunks if not _is_probably_toc_only_chunk(c)]
            temp_chunks = temp_chunks[:limit]
            for chunk in temp_chunks:
                results.append({
                    "source": "temp",
                    "id": getattr(chunk, "id", None),
                    "document_id": chunk.temp_document_id,
                    "chunk_index": chunk.chunk_index,
                    "content": chunk.content,
                    "domain": chunk.domain,
                    "category": chunk.category,
                    "doc_name": chunk.doc_name,
                    "section_id": chunk.section_id,
                    "chunk_type": getattr(chunk, "chunk_type", None),
                })

        return results
