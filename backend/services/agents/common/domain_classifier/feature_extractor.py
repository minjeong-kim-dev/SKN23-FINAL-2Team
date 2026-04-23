"""
File    : backend/services/agents/common/domain_classifier/feature_extractor.py
Author  : 김다빈
Create  : 2026-04-21

Description :
    CAD JSON → 도메인 분류용 피처 벡터 변환기.
    구조적·기하적 특성만 사용해 언어 독립적 분류 달성.

    ※ 언어 독립성 원칙:
       레이어명 키워드(한국어/영어/스페인어), TEXT 내용 정규식,
       블록명 키워드 등 언어 의존 피처를 전면 제거.
       대신 엔티티 타입 분포, 기하 통계, 레이어 구조 등
       순수 구조적/수치적 피처만 사용.

    피처 구성 (총 85차원):
        [A] 엔티티 타입 비율       12차원
        [B] 엔티티 존재 여부        4차원
        [C] 파생 엔티티 비율        4차원
        [D] 수치 통계               4차원
        [E] drawing_unit 원핫       4차원
        [F] 레이어명 길이 통계      4차원
        [G] 레이어명 스타일 비율    6차원
        [H] AIA 접두어 비율         6차원
        [I] 레이어 분포 집중도      2차원
        [J] 레이어별 엔티티 통계    4차원
        [K] 레이어 속성 패턴        4차원
        [L] 레이어 색상 다양성      2차원
        [M] 엔티티 오버라이드 비율  2차원
        [N] 기하 통계               2차원
        [O] 구조적 밀도 분석        8차원  ← 언어 무관 (구 키워드 대체)
        [P] 형태 분포 분석          8차원  ← 언어 무관 (구 TEXT 패턴 대체)
        [Q] CIRCLE vs ARC 분리      2차원
        [R] 레이어 색상 패턴        2차원
        [S] INSERT/BLOCK 구조 분석  3차원  ← 언어 무관 (구 블록명 키워드 대체)
        [T] 기하 교호작용 비율      2차원

    주요 도메인 구별자 (언어 독립):
        [소방]
        - CIRCLE 비율 ↑, circle_dominance ↑ (스프링클러 헤드)
        - red_layer_ratio ↑ (color=1 레이어)
        - drawing_unit=inch (미국 소방 기준)
        - 블록 반복도 ↑ (같은 헤드 반복)
        [배관]
        - ARC 비율 ↑ (피팅·엘보우)
        - POLYLINE 비율 ↑ (등각도)
        - circle_arc_diff 음수 (ARC 우세)
        [전기]
        - TEXT+MTEXT 비율 ↑ (회로 라벨)
        - AIA E- 접두어 ↑
        - color diversity ↑ (회로별 색상)
        [건축]
        - LINE 비율 ↑ (벽체 선분)
        - HATCH 비율 ↑ (단면 해칭)
        - AIA A- 접두어 ↑
        - entity_type_entropy ↑ (다양한 타입)
        - drawing_unit=mm (한국 건축 기준)

Modification History :
    2026-04-21 | 김다빈 | 최초 작성
    2026-04-21 | 김다빈 | 38차원 → 58차원 확장
    2026-04-21 | 김다빈 | 58차원 → 74차원 (레이어 키워드·텍스트 분석 추가)
    2026-04-22 | 김다빈 | 74차원 → 83차원 (소방/배관 구분 강화)
    2026-04-22 | 김다빈 | 언어 의존 피처 전면 제거 → 구조/기하 피처로 교체
                          O/P/S/T 그룹 재설계, 83차원 유지
    2026-04-23 | 김다빈 | SOLID 타입 추가 (83→85차원), 데이터 정리 (435→404개)
"""

import math
import unicodedata
import re
from collections import Counter

import numpy as np


# ── 타입 목록 ───────────────────────────────────────────────────────────────
ENTITY_TYPES: list[str] = [
    "LINE", "POLYLINE", "BLOCK", "ARC",
    "TEXT", "MTEXT", "HATCH", "ELLIPSE",
    "SPLINE", "CIRCLE", "INSERT", "SOLID",
]
BINARY_ENTITY_TYPES: list[str] = ["HATCH", "ELLIPSE", "SPLINE", "SOLID"]
UNIT_LIST: list[str] = ["mm", "inch", "m", "unknown"]

# AIA 레이어 접두어 (CAD 국제 표준)
AIA_PREFIXES: list[str] = ["a-", "e-", "f-", "m-", "p-", "s-"]


# ── 피처 메타 ───────────────────────────────────────────────────────────────

_FEATURE_NAMES: list[str] = [
    # [A] 엔티티 타입 비율 (12)
    "ent_line_ratio", "ent_polyline_ratio", "ent_block_ratio", "ent_arc_ratio",
    "ent_text_ratio", "ent_mtext_ratio", "ent_hatch_ratio", "ent_ellipse_ratio",
    "ent_spline_ratio", "ent_circle_ratio", "ent_insert_ratio", "ent_solid_ratio",
    # [B] 이진 존재 여부 (4)
    "has_hatch", "has_ellipse", "has_spline", "has_solid",
    # [C] 파생 엔티티 비율 (4)
    "arc_circle_ratio", "text_mtext_ratio", "insert_block_ratio", "hatch_ellipse_ratio",
    # [D] 수치 통계 (4)
    "log_layer_count", "log_entity_count", "entity_per_layer_norm", "layer_count_norm",
    # [E] drawing_unit 원핫 (4)
    "unit_mm", "unit_inch", "unit_m", "unit_unknown",
    # [F] 레이어명 길이 통계 (4)
    "avg_name_len", "std_name_len", "max_name_len", "min_name_len",
    # [G] 레이어명 스타일 비율 (6)
    "korean_ratio", "numeric_ratio", "short_ratio", "upper_ratio",
    "hyphen_ratio", "special_ratio",
    # [H] AIA 접두어 비율 (6)
    "aia_a_ratio", "aia_e_ratio", "aia_f_ratio", "aia_m_ratio", "aia_p_ratio", "aia_s_ratio",
    # [I] 레이어 분포 집중도 (2)
    "max_concentration", "concentration_std",
    # [J] 레이어별 엔티티 통계 (4)
    "avg_ent_per_layer_log", "std_ent_per_layer_log",
    "max_ent_per_layer_log", "min_ent_per_layer_log",
    # [K] 레이어 속성 패턴 (4)
    "off_layer_ratio", "locked_layer_ratio", "not_plottable_ratio", "unique_linetype_norm",
    # [L] 색상 다양성 (2)
    "unique_color_norm", "color_entropy",
    # [M] 오버라이드 비율 (2)
    "color_override_ratio", "linetype_override_ratio",
    # [N] 기하 통계 (2)
    "avg_entity_area_log", "std_entity_area_log",
    # [O] 구조적 밀도 분석 (8) — 언어 무관
    "poly_to_line_ratio", "circle_per_layer_norm", "arc_per_layer_norm",
    "polyline_dominance", "entity_type_entropy", "line_arc_ratio",
    "circle_arc_diff", "dim_entity_ratio",
    # [P] 형태 분포 분석 (8) — 언어 무관
    "bbox_elongation_mean", "bbox_elongation_std", "zero_area_ratio",
    "small_entity_ratio", "text_per_layer_norm",
    "major_circle_ratio", "major_arc_ratio", "major_insert_ratio",
    # [Q] CIRCLE vs ARC 분리 (2)
    "circle_only_ratio", "arc_only_ratio",
    # [R] 레이어 색상 패턴 (2)
    "red_layer_ratio", "yellow_layer_ratio",
    # [S] INSERT/BLOCK 구조 분석 (3) — 언어 무관
    "unique_block_norm", "block_repetition_ratio", "text_to_insert_ratio",
    # [T] 기하 교호작용 (2)
    "circle_dominance", "hatch_to_line_ratio",
]


def get_feature_names() -> list[str]:
    """85차원 피처 이름 목록 반환"""
    return list(_FEATURE_NAMES)


def get_feature_dim() -> int:
    """피처 벡터 차원 수 반환"""
    return len(_FEATURE_NAMES)


# ── 문자열 유틸 ─────────────────────────────────────────────────────────────

def _normalize(text: str) -> str:
    return unicodedata.normalize("NFC", text).lower()

def _has_korean(text: str) -> bool:
    return bool(re.search(r"[\uac00-\ud7a3]", text))

def _is_numeric_only(text: str) -> bool:
    return bool(re.fullmatch(r"[\d.\-]+", text.strip()))

def _is_short(text: str, threshold: int = 5) -> bool:
    return len(text.strip()) < threshold

def _is_upper_only(text: str) -> bool:
    alpha = re.sub(r"[^a-zA-Z]", "", text)
    return len(alpha) > 0 and alpha.isupper()

def _has_hyphen(text: str) -> bool:
    return "-" in text

def _has_special_chars(text: str) -> bool:
    return bool(re.search(r"[\$\|/]", text))

def _aia_prefix(name_lower: str) -> str:
    for p in AIA_PREFIXES:
        if name_lower.startswith(p):
            return p
    return None


# ── 주요 레이어 추출 (entity-weighted) ──────────────────────────────────────

def _get_major_layer_entities(entities: list[dict], threshold: float = 0.5) -> list[dict]:
    """
    엔티티 수 기준 상위 레이어들에 속한 엔티티 목록 반환.
    threshold: 누적 엔티티 비율 기준 (기본 0.5 = 상위 50%)
    언어 무관 — 레이어명 대신 엔티티 수로만 판단.
    """
    if not entities:
        return []

    # 레이어별 엔티티 분류
    layer_ent_map: dict[str, list] = {}
    for e in entities:
        ln = str(e.get("layer", "") or "")
        layer_ent_map.setdefault(ln, []).append(e)

    # 엔티티 수 내림차순 정렬
    sorted_layers = sorted(layer_ent_map.items(), key=lambda x: len(x[1]), reverse=True)

    total = len(entities)
    target = total * threshold
    cumsum = 0
    major = []
    for _, ents in sorted_layers:
        major.extend(ents)
        cumsum += len(ents)
        if cumsum >= target:
            break

    return major


# ── 메인 피처 추출 ──────────────────────────────────────────────────────────

def extract_features(cad_json: dict) -> np.ndarray:
    """
    CAD JSON → 85차원 피처 벡터.

    Parameters
    ----------
    cad_json : dict
        drawing_unit, layers[], entities[] 포함

    Returns
    -------
    np.ndarray  shape=(85,)  dtype=float32
    """
    layers   = cad_json.get("layers", [])
    entities = cad_json.get("entities", [])
    unit_raw = _normalize(str(cad_json.get("drawing_unit", "unknown")))
    unit     = unit_raw if unit_raw in UNIT_LIST else "unknown"

    layer_count  = max(len(layers), 1)
    entity_count = max(len(entities), 1)

    layer_names_low = [_normalize(l.get("name", "")) for l in layers]
    layer_names_raw = [unicodedata.normalize("NFC", l.get("name", "")) for l in layers]

    # ── [A] 엔티티 타입 비율 (12차원) ────────────────────────────────────────
    type_counts: dict[str, int] = {t: 0 for t in ENTITY_TYPES}
    for e in entities:
        t = str(e.get("type", "")).upper()
        if t in type_counts:
            type_counts[t] += 1
    feat_A = np.array(
        [type_counts[t] / entity_count for t in ENTITY_TYPES],
        dtype=np.float32,
    )

    # ── [B] 이진 존재 여부 (4차원) ───────────────────────────────────────────
    feat_B = np.array(
        [1.0 if type_counts[t] > 0 else 0.0 for t in BINARY_ENTITY_TYPES],
        dtype=np.float32,
    )

    # ── [C] 파생 엔티티 비율 (4차원) ─────────────────────────────────────────
    arc_circle   = (type_counts["ARC"]    + type_counts["CIRCLE"])  / entity_count
    text_mtext   = (type_counts["TEXT"]   + type_counts["MTEXT"])   / entity_count
    insert_block = (type_counts["INSERT"] + type_counts["BLOCK"])   / entity_count
    hatch_ell    = (type_counts["HATCH"]  + type_counts["ELLIPSE"]) / entity_count
    feat_C = np.array([arc_circle, text_mtext, insert_block, hatch_ell], dtype=np.float32)

    # ── [D] 수치 통계 (4차원) ────────────────────────────────────────────────
    feat_D = np.array([
        np.log1p(layer_count),
        np.log1p(entity_count),
        min(entity_count / layer_count / 100.0, 1.0),
        min(layer_count / 50.0, 1.0),
    ], dtype=np.float32)

    # ── [E] drawing_unit 원핫 (4차원) ────────────────────────────────────────
    feat_E = np.array(
        [1.0 if unit == u else 0.0 for u in UNIT_LIST],
        dtype=np.float32,
    )

    # ── [F] 레이어명 길이 통계 (4차원) ───────────────────────────────────────
    lengths = [len(n) for n in layer_names_low] if layer_names_low else [0]
    feat_F = np.array([
        np.mean(lengths) / 30.0,
        np.std(lengths)  / 20.0,
        min(np.max(lengths) / 50.0, 1.0),
        np.min(lengths) / 20.0,
    ], dtype=np.float32)

    # ── [G] 레이어명 스타일 비율 (6차원) ─────────────────────────────────────
    feat_G = np.array([
        sum(1 for n in layer_names_raw if _has_korean(n))       / layer_count,
        sum(1 for n in layer_names_raw if _is_numeric_only(n))  / layer_count,
        sum(1 for n in layer_names_raw if _is_short(n))         / layer_count,
        sum(1 for n in layer_names_raw if _is_upper_only(n))    / layer_count,
        sum(1 for n in layer_names_raw if _has_hyphen(n))       / layer_count,
        sum(1 for n in layer_names_raw if _has_special_chars(n))/ layer_count,
    ], dtype=np.float32)

    # ── [H] AIA 접두어 비율 (6차원) ──────────────────────────────────────────
    # A-: 건축, E-: 전기, F-: 소방, M-/P-: 배관, S-: 구조
    aia_counts = {p: 0 for p in AIA_PREFIXES}
    for n in layer_names_low:
        p = _aia_prefix(n)
        if p:
            aia_counts[p] += 1
    feat_H = np.array(
        [aia_counts[p] / layer_count for p in AIA_PREFIXES],
        dtype=np.float32,
    )

    # ── [I] 레이어 분포 집중도 (2차원) ───────────────────────────────────────
    layer_ent_counts = []
    for l in layers:
        lec = l.get("entity_count", 0)
        if isinstance(lec, (int, float)):
            layer_ent_counts.append(float(lec))

    if layer_ent_counts and sum(layer_ent_counts) > 0:
        total = sum(layer_ent_counts)
        props = [c / total for c in layer_ent_counts]
        max_conc = max(props)
        conc_std = np.std(props)
    else:
        max_conc = 1.0
        conc_std = 0.0
    feat_I = np.array([max_conc, min(conc_std * 10.0, 1.0)], dtype=np.float32)

    # ── [J] 레이어별 엔티티 카운트 통계 (4차원) ──────────────────────────────
    if layer_ent_counts:
        feat_J = np.array([
            np.log1p(np.mean(layer_ent_counts)) / 10.0,
            np.log1p(np.std(layer_ent_counts) if len(layer_ent_counts) > 1 else 0.0) / 10.0,
            np.log1p(np.max(layer_ent_counts)) / 10.0,
            np.log1p(np.min(layer_ent_counts)) / 10.0,
        ], dtype=np.float32)
    else:
        feat_J = np.array([
            np.log1p(entity_count) / 10.0, 0.0,
            np.log1p(entity_count) / 10.0, 0.0,
        ], dtype=np.float32)

    # ── [K] 레이어 속성 패턴 (4차원) ─────────────────────────────────────────
    off_count        = sum(1 for l in layers if not l.get("is_on", True))
    locked_count     = sum(1 for l in layers if l.get("is_locked", False))
    not_plot_count   = sum(1 for l in layers if not l.get("is_plottable", True))
    linetypes        = set(l.get("linetype", "") or "" for l in layers)
    linetypes.discard("")
    unique_lt_norm   = min(len(linetypes) / max(layer_count, 1), 1.0)

    feat_K = np.array([
        off_count      / layer_count,
        locked_count   / layer_count,
        not_plot_count / layer_count,
        unique_lt_norm,
    ], dtype=np.float32)

    # ── [L] 레이어 색상 다양성 (2차원) ───────────────────────────────────────
    colors = [str(l.get("color", "")).strip() for l in layers]
    colors = [c for c in colors if c and c not in ("", "None")]
    unique_colors = len(set(colors))
    unique_color_norm = min(unique_colors / max(layer_count, 1), 1.0)

    if colors:
        color_counter = Counter(colors)
        total_c = len(colors)
        probs = [v / total_c for v in color_counter.values()]
        entropy = -sum(p * math.log2(p) for p in probs if p > 0)
        entropy_norm = min(entropy / 4.0, 1.0)
    else:
        entropy_norm = 0.0

    feat_L = np.array([unique_color_norm, entropy_norm], dtype=np.float32)

    # ── [M] 엔티티 색상·선종 오버라이드 비율 (2차원) ─────────────────────────
    color_override = sum(
        1 for e in entities
        if str(e.get("color", "BYLAYER")).upper() not in ("BYLAYER", "BYBLOCK", "")
    )
    lt_override = sum(
        1 for e in entities
        if e.get("linetype") and str(e.get("linetype", "")).upper()
           not in ("BYLAYER", "BYBLOCK", "CONTINUOUS", "")
    )
    feat_M = np.array([
        color_override / entity_count,
        lt_override    / entity_count,
    ], dtype=np.float32)

    # ── [N] 기하 통계 — bbox 면적 (2차원) ────────────────────────────────────
    areas = []
    for e in entities:
        bb = e.get("bbox")
        if bb:
            try:
                w = abs(float(bb.get("x2", 0) or 0) - float(bb.get("x1", 0) or 0))
                h = abs(float(bb.get("y2", 0) or 0) - float(bb.get("y1", 0) or 0))
                a = w * h
                if np.isfinite(a):
                    areas.append(a)
            except (TypeError, ValueError):
                pass

    if areas:
        avg_area = float(np.mean(areas))
        std_area = float(np.std(areas)) if len(areas) > 1 else 0.0
        feat_N = np.array([
            np.log1p(avg_area) / 20.0,
            np.log1p(std_area) / 20.0,
        ], dtype=np.float32)
    else:
        feat_N = np.array([0.0, 0.0], dtype=np.float32)

    # ── [O] 구조적 밀도 분석 (8차원) ─────────────────────────────────────────
    # 언어 무관 — 엔티티 타입 밀도·분포 특성
    #
    # 1) poly_to_line_ratio: POLYLINE / (LINE + POLYLINE) — 등각 배관 도면은 poly 많음
    # 2) circle_per_layer: CIRCLE 밀도 (소방: 레이어당 원이 많음)
    # 3) arc_per_layer: ARC 밀도
    # 4) polyline_dominance: POLYLINE / (POLYLINE + ARC) — 배관 등각도 특화
    #    배관=0.85 vs 건축=0.74 vs 소방=0.61 vs 전기=0.58
    # 5) entity_type_entropy: 타입 분포 균등도 (건축: 다양, 배관: LINE 편중)
    # 6) line_arc_ratio: LINE / (ARC + LINE) — 건축은 직선 압도적
    # 7) circle_arc_diff: (CIRCLE - ARC) / (CIRCLE + ARC) — 소방(+) vs 배관(-)
    # 8) dim_entity_ratio: DIMENSION 엔티티 비율 — 건축 특화

    line_cnt   = type_counts["LINE"]
    poly_cnt   = type_counts["POLYLINE"]
    circle_cnt = type_counts["CIRCLE"]
    arc_cnt    = type_counts["ARC"]
    # INSERT+BLOCK 합산 (JSON 변환기에 따라 INSERT가 BLOCK으로 기록되는 경우 대비)
    insert_cnt = type_counts["INSERT"] + type_counts["BLOCK"]

    poly_to_line = poly_cnt / (line_cnt + poly_cnt + 1e-8)

    # 레이어당 밀도 — 최대 1로 클리핑 (정규화)
    circle_per_layer = min(circle_cnt / layer_count / 20.0, 1.0)
    arc_per_layer    = min(arc_cnt    / layer_count / 20.0, 1.0)
    # 배관 vs 소방 추가 구별자: POLYLINE / (POLYLINE + ARC)
    # 배관 등각도는 POLYLINE 중심, 소방 배관은 ARC 중심
    polyline_dominance = poly_cnt / (poly_cnt + arc_cnt + 1e-8)

    # 엔티티 타입 엔트로피 — 타입 다양성 (건축: 높음)
    type_probs = [type_counts[t] / entity_count for t in ENTITY_TYPES if type_counts[t] > 0]
    ent_entropy = -sum(p * math.log2(p) for p in type_probs if p > 0) if type_probs else 0.0
    max_entropy = math.log2(len(ENTITY_TYPES))  # 최대 ~3.46비트
    ent_entropy_norm = min(ent_entropy / max_entropy, 1.0) if max_entropy > 0 else 0.0

    line_arc_ratio = line_cnt / (arc_cnt + line_cnt + 1e-8)
    circle_arc_diff = (circle_cnt - arc_cnt) / (circle_cnt + arc_cnt + 1e-8)

    # DIMENSION 엔티티 — 건축 도면의 치수선 (타입명 "DIMENSION")
    dim_cnt = sum(1 for e in entities if str(e.get("type", "")).upper() == "DIMENSION")
    dim_entity_ratio = dim_cnt / entity_count

    feat_O = np.array([
        poly_to_line,
        circle_per_layer,
        arc_per_layer,
        polyline_dominance,
        ent_entropy_norm,
        line_arc_ratio,
        circle_arc_diff,
        dim_entity_ratio,
    ], dtype=np.float32)

    # ── [P] 형태 분포 분석 (8차원) ───────────────────────────────────────────
    # 언어 무관 — bbox 기하 통계 + 주요 레이어 엔티티 분포
    #
    # 1-2) bbox 종횡비 평균·표준편차 (소방 원: 1.0, 배관 선: 크고 가변)
    # 3)   zero_area_ratio: 면적=0 엔티티 비율 (순수 선형, 배관·건축 높음)
    # 4)   small_entity_ratio: 면적 중앙값 이하 비율 (소방 헤드: 소형 밀집)
    # 5)   text_per_layer: TEXT+MTEXT 레이어당 밀도 (전기: 높음)
    # 6)   major_circle_ratio: 주요 레이어(상위50%) CIRCLE / 전체 CIRCLE
    # 7)   major_arc_ratio: 주요 레이어 ARC / 전체 ARC
    # 8)   major_insert_ratio: 주요 레이어 INSERT / 전체 INSERT

    # bbox 종횡비
    elongations = []
    zero_area_count = 0
    for e in entities:
        bb = e.get("bbox")
        if bb:
            try:
                w = abs(float(bb.get("x2", 0) or 0) - float(bb.get("x1", 0) or 0))
                h = abs(float(bb.get("y2", 0) or 0) - float(bb.get("y1", 0) or 0))
                a = w * h
                if not np.isfinite(a):
                    continue
                if a < 1e-6:
                    zero_area_count += 1
                else:
                    ratio = max(w, h) / (min(w, h) + 1e-8)
                    if np.isfinite(ratio):
                        elongations.append(min(ratio, 100.0))  # 극단값 클리핑
            except (TypeError, ValueError):
                pass

    if elongations:
        elong_mean = float(np.mean(elongations)) / 100.0  # 정규화
        elong_std  = float(np.std(elongations))  / 100.0
    else:
        elong_mean = 0.0
        elong_std  = 0.0

    zero_area_ratio = zero_area_count / entity_count

    # 면적 중앙값 이하 비율
    if areas:
        median_area = float(np.median(areas))
        small_entity_ratio = sum(1 for a in areas if a <= median_area) / len(areas)
    else:
        small_entity_ratio = 0.5

    text_cnt = type_counts["TEXT"] + type_counts["MTEXT"]
    text_per_layer = min(text_cnt / layer_count / 20.0, 1.0)

    # 주요 레이어 엔티티 — 엔티티 수 상위 50% 레이어 기준
    major_ents = _get_major_layer_entities(entities, threshold=0.5)
    major_total = max(len(major_ents), 1)

    major_circle = sum(1 for e in major_ents if str(e.get("type","")).upper() == "CIRCLE")
    major_arc    = sum(1 for e in major_ents if str(e.get("type","")).upper() == "ARC")
    major_insert = sum(1 for e in major_ents if str(e.get("type","")).upper() in ("INSERT","BLOCK"))

    # 전체 대비 주요 레이어 집중도 (0=분산, 1=주요 레이어에 집중)
    major_circle_ratio = major_circle / (circle_cnt + 1e-8)
    major_arc_ratio    = major_arc    / (arc_cnt    + 1e-8)
    major_insert_ratio = major_insert / (insert_cnt + 1e-8)

    feat_P = np.array([
        min(elong_mean, 1.0),
        min(elong_std,  1.0),
        zero_area_ratio,
        small_entity_ratio,
        text_per_layer,
        min(major_circle_ratio, 1.0),
        min(major_arc_ratio,    1.0),
        min(major_insert_ratio, 1.0),
    ], dtype=np.float32)

    # ── [Q] CIRCLE vs ARC 분리 (2차원) ──────────────────────────────────────
    # 소방: CIRCLE ↑ / 배관: ARC ↑
    circle_ratio = circle_cnt / entity_count
    arc_ratio    = arc_cnt    / entity_count
    feat_Q = np.array([circle_ratio, arc_ratio], dtype=np.float32)

    # ── [R] 레이어 색상 패턴 (2차원) ─────────────────────────────────────────
    # AutoCAD 색상 인덱스 — 국제 공통 (숫자 코드)
    # color=1(빨강): 소방 도면 관행 / color=2,3(노랑/초록): 전기 관행
    layer_colors = []
    for l in layers:
        raw = l.get("color", "")
        try:
            layer_colors.append(int(str(raw).strip()))
        except (ValueError, TypeError):
            pass

    total_layc = max(len(layer_colors), 1)
    red_layer_ratio    = sum(1 for c in layer_colors if c == 1) / total_layc
    yellow_layer_ratio = sum(1 for c in layer_colors if c in (2, 3)) / total_layc
    feat_R = np.array([red_layer_ratio, yellow_layer_ratio], dtype=np.float32)

    # ── [S] INSERT/BLOCK 구조 분석 (3차원) ───────────────────────────────────
    # 언어 무관 — 블록명 키워드 대신 통계적 구조 분석
    #
    # 1) unique_block_types_norm: 고유 블록명 수 / sqrt(INSERT 수)
    #    소방: 소수 블록 반복 → 낮음 / 전기: 다양한 심볼 → 높음
    # 2) block_repetition_ratio: 최다 블록명 비율 — 소방은 같은 헤드 반복
    # 3) text_to_insert_ratio: (TEXT+MTEXT) / (INSERT+1) capped
    #    전기: 라벨 많고 심볼 많음 / 소방: 심볼 많고 라벨 적음

    block_names = []
    for e in entities:
        if str(e.get("type", "")).upper() in ("BLOCK", "INSERT"):
            bn = str(e.get("block_name", "") or "").strip()
            if bn:
                block_names.append(bn.upper())

    n_blocks = max(len(block_names), 1)
    unique_blocks = len(set(block_names)) if block_names else 0

    unique_block_norm = min(unique_blocks / math.sqrt(n_blocks), 5.0) / 5.0

    if block_names:
        most_common_count = Counter(block_names).most_common(1)[0][1]
        block_rep_ratio   = most_common_count / n_blocks
    else:
        block_rep_ratio = 0.0

    # 텍스트 대비 인서트 비율 — 전기(텍스트 라벨·심볼 모두 많음), 소방(심볼 많고 텍스트 적음)
    text_to_insert = min(text_cnt / (insert_cnt + 1), 10.0) / 10.0

    feat_S = np.array([
        unique_block_norm,
        block_rep_ratio,
        text_to_insert,
    ], dtype=np.float32)

    # ── [T] 기하 교호작용 비율 (2차원) ───────────────────────────────────────
    # 1) circle_dominance: CIRCLE / (CIRCLE + ARC) — 소방(↑) vs 배관(↓)
    # 2) hatch_to_line_ratio: HATCH / (LINE + 1e-8) capped — 건축(단면 해칭) ↑
    circle_dominance  = circle_cnt / (circle_cnt + arc_cnt + 1e-8)
    hatch_to_line     = min(type_counts["HATCH"] / (line_cnt + 1e-8), 1.0)
    feat_T = np.array([circle_dominance, hatch_to_line], dtype=np.float32)

    # ── 최종 결합 (12+4+4+4+4+4+6+6+2+4+4+2+2+2+8+8+2+2+3+2 = 85차원) ───────
    return np.concatenate([
        feat_A,   # 12  엔티티 타입 비율
        feat_B,   # 4   이진 존재 여부
        feat_C,   # 4   파생 엔티티 비율
        feat_D,   # 4   수치 통계
        feat_E,   # 4   drawing_unit
        feat_F,   # 4   레이어명 길이
        feat_G,   # 6   레이어명 스타일
        feat_H,   # 6   AIA 접두어
        feat_I,   # 2   레이어 분포 집중도
        feat_J,   # 4   레이어별 엔티티 통계
        feat_K,   # 4   레이어 속성 패턴
        feat_L,   # 2   색상 다양성
        feat_M,   # 2   오버라이드 비율
        feat_N,   # 2   기하 통계
        feat_O,   # 8   구조적 밀도 분석 (언어 무관)
        feat_P,   # 8   형태 분포 분석 (언어 무관)
        feat_Q,   # 2   CIRCLE vs ARC 분리 (소방/배관 핵심 구별자)
        feat_R,   # 2   레이어 색상 패턴 (소방=빨강, 전기=노랑)
        feat_S,   # 3   INSERT/BLOCK 구조 분석 (언어 무관)
        feat_T,   # 2   기하 교호작용 비율
    ])
