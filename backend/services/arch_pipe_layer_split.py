"""
건축(A-/S-)·배관(MEP)·보조(aux) 레이어 분리 — 배관 검토 시 건축을 참조 기준으로 둡니다.

스키마 `piping_split_v1` 계약(요약):
  - arch_reference / mep_review: 엔티티에 **layer_role** 필드(arch|mep|aux|unknown)가 붙을 수 있음
  - layer_roles: 도면 내 **레이어명 → 역할** (역할의 단일 조회용)
  - layers_indexed: 레이어를 인덱스로 묶은 요약(토큰 절감·UI용)
  - spatial_hints: arch–MEP bbox **근접** 후보(거리, mm; 토큰 상한 PIPING_SPATIAL_HINTS_MAX)

레이어 역할 결정 우선순위:
  1. DB mapping_rules.layer_role (명시적 오버라이드) — org_id 제공 시
  2. NCS식 M/P 접두(설정) + 정규식 휴리스틱
  3. "unknown" → 검토 풀 포함 여부는 PIPING_REVIEW_INCLUDE_UNKNOWN
"""

from __future__ import annotations

import logging
import math
import re
from typing import Any, Literal

from backend.services.agents.piping.sub.mapping import _is_ignored_layer

LayerRole = Literal["arch", "mep", "aux", "unknown"]

_ARCH_PREFIX_RE = re.compile(r"^(A-|S-)", re.IGNORECASE)
_NCS_MEP_PREFIX_RE = re.compile(r"^(M-|P-)", re.IGNORECASE)
# 배관·기계/위생 추정 키워드
_MEP_HINT_RE = re.compile(
    r"(^L\d+|GAS|PIPE|PIPING|MEP|HVAC|SPRINK|CWS|HWS|CWR|HWR|"
    r"DRAIN|VAV|TEX$|DUAL|CHW|HOT|COLD|FW|RISER|VALVE|MANHOLE|DUCT|PUMP|"
    r"PFW|HFG|FIRE|FM-|FP-|ELEC-F|"
    r"가스|배관|급수|배수|소화|위생|기계|냉난방|덕트|펌프|밸브|배기|급기|환기)",
    re.IGNORECASE,
)

_VALID_ROLES: frozenset[str] = frozenset({"arch", "mep", "aux"})


def classify_layer_role(
    name: str,
    db_role_map: dict[str, str] | None = None,
    *,
    ncs_mep_prefix: bool = True,
) -> LayerRole:
    """
    레이어명 → 역할 분류.
    db_role_map: {source_key: "arch"|"mep"|"aux"} — 있으면 DB 규칙을 최우선 적용.
    """
    n = (name or "").strip()
    if not n:
        return "unknown"

    if db_role_map:
        db_role = db_role_map.get(n) or db_role_map.get(n.upper())
        if db_role in _VALID_ROLES:
            return db_role  # type: ignore[return-value]

    if _ARCH_PREFIX_RE.match(n):
        return "arch"
    if ncs_mep_prefix and _NCS_MEP_PREFIX_RE.match(n):
        return "mep"
    if _is_ignored_layer(n):
        return "aux"
    if _MEP_HINT_RE.search(n) or re.match(r"^L\d", n, re.IGNORECASE):
        return "mep"
    return "unknown"


def _entity_layer(e: dict) -> str:
    return str(e.get("layer") or "")


def entity_layer_role(
    e: dict,
    db_role_map: dict[str, str] | None = None,
    *,
    ncs_mep_prefix: bool = True,
) -> LayerRole:
    return classify_layer_role(
        _entity_layer(e), db_role_map=db_role_map, ncs_mep_prefix=ncs_mep_prefix
    )


def split_entities_by_layer_role(
    entities: list[dict],
    db_role_map: dict[str, str] | None = None,
    *,
    include_unknown_in_review: bool = True,
    ncs_mep_prefix: bool = True,
) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """
    (arch, mep[±unknown] 검토, aux, unknown만 통계용).

    include_unknown_in_review=False 이면 role==unknown 은 review 에 넣지 않고 unknown 목록에만 둡니다.
    """
    arch: list[dict] = []
    aux: list[dict] = []
    review: list[dict] = []
    unknown: list[dict] = []
    for e in entities or []:
        if not isinstance(e, dict):
            continue
        role = entity_layer_role(
            e, db_role_map=db_role_map, ncs_mep_prefix=ncs_mep_prefix
        )
        if role == "arch":
            arch.append(e)
        elif role == "aux":
            aux.append(e)
        elif role == "mep":
            review.append(e)
        else:
            unknown.append(e)
            if include_unknown_in_review:
                review.append(e)

    if db_role_map and unknown:
        logging.debug(
            "[LayerSplit] unknown 레이어 %d건 — DB 오버라이드 없음(휴리스틱). mapping_rules.layer_role 권장.",
            len(unknown),
        )
    return arch, review, aux, unknown


def _filter_by_handles(entities: list[dict], handles: set[str]) -> list[dict]:
    if not handles:
        return list(entities)
    return [e for e in entities if str(e.get("handle", "")) in handles]


def _bbox_extents(b: dict[str, Any] | None) -> tuple[float, float, float, float] | None:
    if not b or not isinstance(b, dict):
        return None
    try:
        if "x1" in b and "x2" in b and "y1" in b and "y2" in b:
            return float(b["x1"]), float(b["y1"]), float(b["x2"]), float(b["y2"])
        if "min_x" in b and "max_x" in b and "min_y" in b and "max_y" in b:
            return (
                float(b["min_x"]),
                float(b["min_y"]),
                float(b["max_x"]),
                float(b["max_y"]),
            )
    except (TypeError, ValueError, KeyError):
        return None
    return None


def _separation_2d(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float]
) -> float:
    """축맞춤 사각형 최소 이격(겹침이면 0)."""
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    if ax1 > ax2:
        ax1, ax2 = ax2, ax1
    if ay1 > ay2:
        ay1, ay2 = ay2, ay1
    if bx1 > bx2:
        bx1, bx2 = bx2, bx1
    if by1 > by2:
        by1, by2 = by2, by1
    if ax2 < bx1:
        return bx1 - ax2
    if bx2 < ax1:
        return ax1 - bx2
    if ay2 < by1:
        return by1 - ay2
    if by2 < ay1:
        return ay1 - by2
    return 0.0


def _center(ext: tuple[float, float, float, float]) -> tuple[float, float]:
    x1, y1, x2, y2 = ext
    return (x1 + x2) * 0.5, (y1 + y2) * 0.5


def compute_arch_mep_spatial_hints(
    arch_entities: list[dict],
    mep_entities: list[dict],
    *,
    max_pairs: int = 32,
) -> dict[str, Any]:
    """
    각 MEP 엔티티에 대해 가장 가까운 arch bbox와의 2D 이격·중심거리(근사)를 담는다.
    max_pairs=0 이면 빈 결과.
    """
    out: list[dict[str, Any]] = []
    if max_pairs <= 0 or not mep_entities or not arch_entities:
        return {
            "description": "arch bbox와 MEP bbox 근접(이격 0=겹침/접촉). mm 단위 추정; 도면 단위는 drawing_unit 참고",
            "pairs": [],
        }

    arch_ext: list[tuple[dict, tuple[float, float, float, float]]] = []
    for e in arch_entities:
        b = e.get("bbox")
        ext = _bbox_extents(b if isinstance(b, dict) else None)
        if ext:
            arch_ext.append((e, ext))

    if not arch_ext:
        return {
            "description": "arch 엔티티에 유효 bbox 없음",
            "pairs": [],
        }

    for mep in mep_entities:
        if len(out) >= max_pairs:
            break
        b = mep.get("bbox")
        me = _bbox_extents(b if isinstance(b, dict) else None)
        if not me:
            continue
        best_a: dict | None = None
        best_d = math.inf
        best_arch_ext = arch_ext[0][1]
        for ae, aext in arch_ext:
            d = _separation_2d(me, aext)
            if d < best_d:
                best_d = d
                best_a = ae
                best_arch_ext = aext
        if best_a is None:
            continue
        c_m = _center(me)
        c_a = _center(best_arch_ext)
        dist_c = math.hypot(c_m[0] - c_a[0], c_m[1] - c_a[1])
        out.append(
            {
                "mep_handle": str(mep.get("handle", "")),
                "mep_layer": str(mep.get("layer", "")),
                "nearest_arch_handle": str(best_a.get("handle", "")),
                "nearest_arch_layer": str(best_a.get("layer", "")),
                "edge_separation_drawing": round(best_d, 4),
                "center_distance_drawing": round(dist_c, 4),
            }
        )
    return {
        "description": "건축 기준(arch) geometry와 MEP의 근접. 규정 이격 판정은 LLM+룰",
        "pairs": out,
    }


def _attach_role(e: dict, role: LayerRole) -> dict:
    if role in _VALID_ROLES or role == "unknown":
        return {**e, "layer_role": role}
    return {**e, "layer_role": "unknown"}


def _build_layer_name_roles(
    entities: list[dict],
    db_role_map: dict[str, str] | None,
    ncs_mep_prefix: bool,
) -> dict[str, str]:
    names: set[str] = set()
    for e in entities:
        ln = str(e.get("layer") or "").strip()
        if ln:
            names.add(ln)
    return {
        ln: classify_layer_role(ln, db_role_map, ncs_mep_prefix=ncs_mep_prefix)
        for ln in sorted(names)
    }


def _build_layers_indexed(
    drawing_data: dict[str, Any],
    layer_name_roles: dict[str, str],
) -> list[dict[str, Any]]:
    layers = drawing_data.get("layers") or []
    counts: dict[str, int] = {}
    for row in layers:
        if not isinstance(row, dict):
            continue
        n = str(row.get("name") or "")
        c = int(row.get("entity_count") or 0)
        counts[n] = c
    for ln in layer_name_roles:
        counts.setdefault(ln, counts.get(ln, 0))
    out: list[dict[str, Any]] = []
    for i, (name, role) in enumerate(sorted(layer_name_roles.items(), key=lambda x: x[0])):
        out.append(
            {
                "index": i,
                "name": name,
                "layer_role": role,
                "entity_count": counts.get(name, 0),
            }
        )
    return out


def build_piping_review_layout(
    drawing_data: dict[str, Any],
    *,
    active_ids: set[str] | None = None,
    focus_entities: list[dict] | None = None,
    org_id: str | None = None,
    include_unknown_in_review: bool | None = None,
    ncs_mep_prefix: bool | None = None,
) -> dict[str, Any]:
    """
    - arch_reference: 건축·구조 — 항상 **전체** (선택/포커스와 무관)
    - mep_review: 배관·검토 대상
    - layer_roles / layers_indexed: JSON·UI에서 구분·토큰용
    - spatial_hints: arch–MEP 근접(옵션)

    include_unknown_in_review / ncs_mep_prefix 가 None이면 config 값 사용.
    """
    from backend.core.config import settings

    if include_unknown_in_review is None:
        include_unknown_in_review = bool(
            getattr(settings, "PIPING_REVIEW_INCLUDE_UNKNOWN", True)
        )
    if ncs_mep_prefix is None:
        ncs_mep_prefix = bool(getattr(settings, "NCS_DISCIPLINE_MEP_PREFIX", True))
    sp_max = int(getattr(settings, "PIPING_SPATIAL_HINTS_MAX", 32))

    db_role_map: dict[str, str] | None = None
    if org_id:
        try:
            from backend.services.agents.piping.sub.mapping import get_layer_role_map

            db_role_map = get_layer_role_map(org_id) or None
        except Exception as exc:
            logging.warning("[LayerSplit] layer_role_map 로드 실패, 휴리스틱만 사용: %s", exc)

    raw = drawing_data.get("entities") or drawing_data.get("elements") or []
    entities: list[dict] = [e for e in raw if isinstance(e, dict)]

    arch_all, mep_all, aux_list, unknown_only = split_entities_by_layer_role(
        entities,
        db_role_map=db_role_map,
        include_unknown_in_review=include_unknown_in_review,
        ncs_mep_prefix=ncs_mep_prefix,
    )
    n_aux = len(aux_list)
    n_unknown = len(unknown_only)
    n_mep_only = sum(
        1
        for e in mep_all
        if entity_layer_role(
            e, db_role_map, ncs_mep_prefix=ncs_mep_prefix
        )
        == "mep"
    )

    target_mep = list(mep_all)
    if focus_entities:
        fh = {
            str(e.get("handle", ""))
            for e in focus_entities
            if isinstance(e, dict) and e.get("handle")
        }
        target_mep = _filter_by_handles(mep_all, fh)
    elif active_ids:
        target_mep = _filter_by_handles(mep_all, set(active_ids))

    layer_name_roles = _build_layer_name_roles(entities, db_role_map, ncs_mep_prefix)
    layers_indexed = _build_layers_indexed(drawing_data, layer_name_roles)

    arch_annot = [_attach_role(e, "arch") for e in arch_all]
    mep_annot = []
    for e in target_mep:
        r = entity_layer_role(e, db_role_map, ncs_mep_prefix=ncs_mep_prefix)
        mep_annot.append(_attach_role(e, r))
    sp = compute_arch_mep_spatial_hints(arch_annot, mep_annot, max_pairs=sp_max)

    out: dict[str, Any] = {
        "schema": "piping_split_v1",
        "layer_role_stats": {
            "arch_entities": len(arch_all),
            "mep_review_entities": len(target_mep),
            "mep_unfiltered": len(mep_all),
            "mep_only_entities": n_mep_only,
            "aux_skipped": n_aux,
            "unknown_count": n_unknown,
            "unknown_merged_into_review": n_unknown if include_unknown_in_review else 0,
            "include_unknown_in_review": include_unknown_in_review,
            "db_role_overrides": len(db_role_map) if db_role_map else 0,
        },
        "layer_roles": layer_name_roles,
        "layers_indexed": layers_indexed,
        "spatial_hints": sp,
        "arch_reference": {
            "description": "건축·구조 — 배관·설비 기준(벽·슬라브·기둥). 엔티티에 layer_role=arch",
            "entities": arch_annot,
            "entity_count": len(arch_annot),
        },
        "mep_review": {
            "description": "배관·기계/위생 검토 대상. layer_role mep|unknown(옵션)",
            "entities": mep_annot,
            "entity_count": len(mep_annot),
        },
        "entities": mep_annot,
        "entity_count": len(mep_annot),
    }
    return out
