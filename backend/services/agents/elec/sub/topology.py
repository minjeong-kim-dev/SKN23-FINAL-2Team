"""
File    : backend/services/agents/elec/sub/topology.py
Author  : 김지우
Create  : 2026-04-24
Modified: 2026-05-04
  - [고도화] 공간 그리드 인덱스 도입 (O(N²) → O(N·k))
  - [고도화] T-접합(T-junction) 감지: 끝점이 선 중간에 닿는 분기 회로 인식
  - [고도화] Annotation Bridging: L1/L2 텍스트로 끊긴 선도 하나의 회로로 인식
  - [고도화] unit_factor 파라미터 추가 (inch 도면도 mm 기준으로 정확 처리)
  - [신규] DEVICE(조명/스위치/콘센트) → circuit_run 연결 로직 추가
Description : CAD LINE/WIRE 끝점 근접으로 전기 회로 경로(circuit_run)를 구성하고
              연결된 분전반·기기를 식별합니다.

출력 스키마:
  circuit_runs: [
    {
      run_id          : int,
      handles         : [str, ...],
      total_length_mm : float,              # mm 환산 총 길이
      voltage         : float,
      cable_sqmm       : float,
      connected_panels : [str, ...],
      connected_devices: [{handle, category, subtype}, ...]   # 조명/스위치/콘센트 등
    }, ...
  ]
  panel_graph        : {panel_handle: [handle, ...]}
  broken_segments    : [{handle_a, handle_b, gap_mm, midpoint}, ...]
  virtual_connections: [{from_handle, to_handle, labels, gap_mm}, ...]
  summary            : {run_count, total_lines, unconnected_wires, ...}
"""
from __future__ import annotations

import logging
import math
import re
from collections import defaultdict
from typing import Any

_log = logging.getLogger(__name__)

# ── 상수 ──────────────────────────────────────────────────────────────────────
_CONN_TOL             = 50.0    # 끝점 연결 허용 오차 (도면 단위, mm 기준)
_BREAK_DETECT_MAX_MM  = 200.0   # 이 거리 이내 미연결 쌍 → 단선 후보 (mm)
_BLOCK_CONN_TOL_MUL   = 1.5
_MAX_LINES            = 5000
_NOISE_LINE_MAX_MM    = 100.0   # 이 미만 고립 선은 노이즈로 제거
_ANNOTATION_GAP_MAX_MM= 500.0   # 주석 교량 최대 선간 거리 (mm)
_ANNOTATION_NEAR_MM   = 100.0   # 주석이 선과 이 거리 이내면 교량 후보
_T_PARAM_TOL          = 0.05    # T-접합: 선분의 5%~95% 위치만 인정

_LINE_RAW   = frozenset({"LINE", "ARC", "POLYLINE", "LWPOLYLINE", "SPLINE"})
_BLOCK_RAW  = frozenset({"INSERT", "BLOCK"})
_TEXT_RAW   = frozenset({"TEXT", "MTEXT"})
_PANEL_PREFIXES = ("PNL", "MCC", "CB", "MCB", "MCCB", "TR")

# 디바이스로 인정하는 카테고리 집합
# elec_attr_extractor 또는 mapping_agent가 block에 부여하는 category 값
_DEVICE_CATEGORIES: frozenset[str] = frozenset({
    "LIGHT",        # 조명 기구
    "EXIT_LIGHT",   # 비상유도등
    "EMERGENCY",    # 비상등
    "SWITCH",       # 스위치
    "SOCKET",       # 콘센트
    "OUTLET",       # 아울렛 (SOCKET 동의어)
    "FAN",          # 환풍기
    "MOTOR",        # 소형 모터
    "SENSOR",       # 감지기(연기·열)
    "HEATER",       # 전기 히터
})

# 블록명 접두사로 디바이스를 판별하는 패턴 (category 필드가 없는 경우 폴백)
_DEVICE_NAME_RE = re.compile(
    r"(LIGHT|LT|LAMP|EXIT|EM|SW|SWITCH|SOCKET|OUTLET|PLUG|FAN|MOTOR|SENSOR|HEATER)",
    re.IGNORECASE,
)

# 전기 회로 주석 패턴: L1, L2, N, PE, CB-1 등
_ELEC_ANN_RE = re.compile(
    r"^(?:L\d+|N|PE|GND|GR|E|CB[-_]?\d+|MCB[-_]?\d+|MCCB[-_]?\d+|[A-Z]{1,3}\d+)$",
    re.IGNORECASE,
)


# ── 기하 헬퍼 ─────────────────────────────────────────────────────────────────

def _pt(d: dict, *keys) -> tuple[float, float] | None:
    for k in keys:
        p = d.get(k)
        if isinstance(p, dict) and "x" in p:
            try:
                return float(p["x"]), float(p["y"])
            except (TypeError, ValueError):
                pass
    return None


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _sub(a, b):
    return a[0] - b[0], a[1] - b[1]


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _endpoints(e: dict) -> tuple[tuple | None, tuple | None]:
    rt = str(e.get("raw_type") or "").upper()
    if rt in ("POLYLINE", "LWPOLYLINE"):
        vts = e.get("vertices") or e.get("points") or []
        if len(vts) >= 2:
            try:
                return (float(vts[0]["x"]), float(vts[0]["y"])), \
                       (float(vts[-1]["x"]), float(vts[-1]["y"]))
            except (KeyError, TypeError, ValueError):
                pass
    s = _pt(e, "start_point", "start", "position", "center")
    t = _pt(e, "end_point", "end")
    return s, t


def _point_segment(p, a, b):
    """점 p에서 선분 ab까지의 최단거리와 매개변수 t 반환."""
    ab = _sub(b, a)
    ab2 = _dot(ab, ab)
    if ab2 <= 1e-9:
        return _dist(p, a), 0.0
    t = max(0.0, min(1.0, _dot(_sub(p, a), ab) / ab2))
    proj = (a[0] + ab[0] * t, a[1] + ab[1] * t)
    return _dist(p, proj), t


# ── 디바이스 판별 헬퍼 ────────────────────────────────────────────────────────

def _is_device(block: dict) -> bool:
    """
    블록이 전기 기구(조명, 스위치, 콘센트 등)인지 판별한다.

    판별 우선순위:
      1. block.category 필드 — elec_attr_extractor 또는 mapping_agent가 부여한 확정 카테고리
      2. effective_name 또는 block_name 패턴 — category 필드가 없을 때 이름 기반 폴백
    """
    # 1순위: category 필드 직접 확인
    category = str(block.get("category") or "").upper().strip()
    if category and category in _DEVICE_CATEGORIES:
        return True

    # 2순위: 블록 이름 패턴 매칭
    name = str(
        block.get("effective_name") or
        block.get("block_name") or
        block.get("standard_name") or ""
    ).upper()
    if name and bool(_DEVICE_NAME_RE.search(name)):
        return True

    return False


def _ann_text(e: dict) -> str:
    return str(e.get("text") or e.get("content") or "").strip()


def _ann_pos(e: dict) -> tuple | None:
    return _pt(e, "position", "insert_point", "center")


def _is_elec_ann(text: str) -> bool:
    return bool(_ELEC_ANN_RE.match(text.strip()))


# ── 공간 그리드 인덱스 ────────────────────────────────────────────────────────

def _build_grid(
    eps_list: list[tuple[tuple | None, tuple | None]],
    cell: float,
) -> dict[tuple[int, int], list[int]]:
    grid: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i, (s, t) in enumerate(eps_list):
        for p in (s, t):
            if p:
                grid[(int(p[0] // cell), int(p[1] // cell))].append(i)
    return dict(grid)


def _neighbors(i: int, eps_list, grid, cell) -> set[int]:
    result: set[int] = set()
    for p in eps_list[i]:
        if p:
            cx, cy = int(p[0] // cell), int(p[1] // cell)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    result.update(grid.get((cx + dx, cy + dy), []))
    result.discard(i)
    return result


# ── Union-Find ────────────────────────────────────────────────────────────────

class _UF:
    def __init__(self, n: int):
        self.p = list(range(n))

    def find(self, x: int) -> int:
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, x: int, y: int) -> None:
        px, py = self.find(x), self.find(y)
        if px != py:
            self.p[px] = py

    def groups(self) -> dict[int, list[int]]:
        g: dict[int, list[int]] = defaultdict(list)
        for i in range(len(self.p)):
            g[self.find(i)].append(i)
        return dict(g)


# ── 메인 클래스 ───────────────────────────────────────────────────────────────

class ElecTopologyBuilder:
    """전기 도면 회로 경로 및 분전반 연결 그래프 구성.

    개선 사항 (2026-05-04):
      - 공간 그리드 인덱스: 대형 도면 O(N·k) 성능 확보
      - T-접합 감지: 선 끝점이 다른 선 중간에 닿는 분기 회로 인식
      - Annotation Bridging: L1/L2 등 텍스트로 끊긴 선도 하나의 회로로 인식
      - unit_factor: inch 도면도 mm 기준으로 정확하게 처리
    """

    def __init__(self, tolerance: float = _CONN_TOL):
        self.tol = tolerance

    def build(self, elements: list[dict], unit_factor: float = 1.0) -> dict:
        """
        Args:
            elements   : 도면 엔티티 리스트
            unit_factor: drawing_unit → mm 변환 계수 (1.0=mm, 25.4=inch)
        """
        def _etype(e): return str(e.get("raw_type") or e.get("type") or "").upper()

        lines  = [e for e in elements if _etype(e) in _LINE_RAW  and e.get("handle")]
        blocks = [e for e in elements if _etype(e) in _BLOCK_RAW and e.get("handle")]
        texts  = [e for e in elements
                  if _etype(e) in _TEXT_RAW
                  and _is_elec_ann(_ann_text(e))
                  and _ann_pos(e) is not None]

        if len(lines) > _MAX_LINES:
            _log.warning("[ElecTopology] LINE %d개 초과 — 앞 %d개만 처리", len(lines), _MAX_LINES)
            lines = lines[:_MAX_LINES]

        # ── 끝점 사전 구성 ─────────────────────────────────────────────────
        eps_list: list[tuple] = [_endpoints(e) for e in lines]
        cell = self.tol * 2
        grid = _build_grid(eps_list, cell)
        uf   = _UF(len(lines))

        # ── [1] 끝점-끝점 연결 (그리드 최적화) ────────────────────────────
        for i in range(len(lines)):
            si, ti = eps_list[i]
            pts_i = [p for p in (si, ti) if p]
            if not pts_i:
                continue
            for j in _neighbors(i, eps_list, grid, cell):
                if j <= i:
                    continue
                sj, tj = eps_list[j]
                pts_j = [p for p in (sj, tj) if p]
                if any(_dist(pi, pj) <= self.tol for pi in pts_i for pj in pts_j):
                    uf.union(i, j)

        # ── [2] T-접합 감지: 끝점 → 다른 선의 중간 ───────────────────────
        wide_cell = self.tol * 6
        wide_grid = _build_grid(eps_list, wide_cell)
        for i in range(len(lines)):
            si, ti = eps_list[i]
            pts_i = [p for p in (si, ti) if p]
            if not pts_i:
                continue
            for j in _neighbors(i, eps_list, wide_grid, wide_cell):
                if j == i or uf.find(i) == uf.find(j):
                    continue
                sj, tj = eps_list[j]
                if not sj or not tj:
                    continue
                for pi in pts_i:
                    d, t_param = _point_segment(pi, sj, tj)
                    if d <= self.tol and _T_PARAM_TOL < t_param < (1 - _T_PARAM_TOL):
                        uf.union(i, j)
                        break

        # ── [3] Annotation Bridging ───────────────────────────────────────
        # L1, L2 등 텍스트가 선 사이에 있어 끊겨 있어도 연결로 처리
        virtual_connections: list[dict] = []
        if texts:
            gap_max  = _ANNOTATION_GAP_MAX_MM / max(unit_factor, 1e-9)
            near_tol = _ANNOTATION_NEAR_MM    / max(unit_factor, 1e-9)
            for i in range(len(lines)):
                si, ti = eps_list[i]
                pts_i = [p for p in (si, ti) if p]
                if not pts_i:
                    continue
                for j in range(i + 1, len(lines)):
                    if uf.find(i) == uf.find(j):
                        continue
                    sj, tj = eps_list[j]
                    pts_j = [p for p in (sj, tj) if p]
                    if not pts_j:
                        continue
                    pairs = [(pa, pb, _dist(pa, pb)) for pa in pts_i for pb in pts_j]
                    pa, pb, gap = min(pairs, key=lambda x: x[2])
                    if gap <= self.tol or gap > gap_max:
                        continue
                    # 두 끝점 사이에 주석이 있는지 확인
                    matched_labels, matched_handles = [], []
                    for ann in texts:
                        pos = _ann_pos(ann)
                        if pos:
                            d, _ = _point_segment(pos, pa, pb)
                            if d <= near_tol:
                                matched_labels.append(_ann_text(ann))
                                if ann.get("handle"):
                                    matched_handles.append(str(ann["handle"]))
                    if matched_labels:
                        uf.union(i, j)
                        virtual_connections.append({
                            "from_handle": str(lines[i].get("handle") or ""),
                            "to_handle":   str(lines[j].get("handle") or ""),
                            "annotation_handles": matched_handles,
                            "labels":   matched_labels,
                            "gap":      round(gap, 2),
                            "gap_mm":   round(gap * unit_factor, 2),
                        })

        # ── circuit_runs 구성 ─────────────────────────────────────────────
        circuit_runs: list[dict] = []
        for root, idxs in uf.groups().items():
            group = [lines[i] for i in idxs]
            raw_len = sum(float(e.get("length") or 0) for e in group)
            voltages = [float(e["voltage"])    for e in group if e.get("voltage")]
            sqmms    = [float(e["cable_sqmm"]) for e in group if e.get("cable_sqmm")]
            circuit_runs.append({
                "run_id":          root,
                "handles":         [str(e.get("handle") or "") for e in group],
                "total_length":    round(raw_len, 2),
                "total_length_mm": round(raw_len * unit_factor, 2),
                "voltage":    voltages[0] if voltages else 0.0,
                "cable_sqmm": sqmms[0]    if sqmms    else 0.0,
                "connected_panels":  [],
                # 이 회로에 연결된 전기 기구 목록 (조명, 스위치, 콘센트 등)
                "connected_devices": [],
            })

        # ── 분전반-회로 연결 ──────────────────────────────────────────────
        handle_to_idx = {str(e.get("handle") or ""): i for i, e in enumerate(lines)}
        panel_graph: dict[str, list[str]] = {}
        blk_tol = self.tol * _BLOCK_CONN_TOL_MUL

        for block in blocks:
            bh = str(block.get("handle") or "")
            bn = str(
                block.get("effective_name") or
                block.get("block_name") or
                block.get("standard_name") or ""
            ).upper()
            if not any(bn.startswith(p) for p in _PANEL_PREFIXES):
                continue
            bc = _pt(block, "center", "position", "insert_point")
            if not bc:
                continue
            panel_graph[bh] = []
            for run in circuit_runs:
                for hi in run["handles"]:
                    idx = handle_to_idx.get(hi)
                    if idx is None:
                        continue
                    si, ti = eps_list[idx]
                    for ep in filter(None, (si, ti)):
                        if _dist(bc, ep) <= blk_tol:
                            run["connected_panels"].append(bh)
                            panel_graph[bh].append(hi)
                            break

        # ── 디바이스(조명/스위치/콘센트 등) → circuit_run 연결 ────────────
        # 분전반과 달리 디바이스는 panel_graph에 등록하지 않고
        # circuit_run의 connected_devices 리스트에만 기록한다.
        # 판별 기준:
        #   1순위: block.category 필드 (elec_attr_extractor 또는 mapping_agent가 부여)
        #   2순위: effective_name 또는 block_name 패턴 매칭 (_DEVICE_NAME_RE)
        device_graph: dict[str, str] = {}  # {device_handle: run_id}

        for block in blocks:
            bh = str(block.get("handle") or "")

            # 이미 분전반으로 처리된 블록은 건너뜀
            if bh in panel_graph:
                continue

            # 디바이스 여부 판별
            if not _is_device(block):
                continue

            bc = _pt(block, "insert_point", "center", "position")
            if not bc:
                continue

            category = str(block.get("category") or "").upper()
            subtype  = str(block.get("subtype")  or "").upper()

            # 회로 끝점과의 거리 기준으로 가장 가까운 circuit_run에 연결
            # 동일 블록이 여러 회로 끝점에 닿을 수 있으나 최근접 1개에만 연결
            best_run  = None
            best_dist = blk_tol  # 허용 오차 이내에서만 연결

            for run in circuit_runs:
                for hi in run["handles"]:
                    idx = handle_to_idx.get(hi)
                    if idx is None:
                        continue
                    si, ti = eps_list[idx]
                    for ep in filter(None, (si, ti)):
                        d = _dist(bc, ep)
                        if d <= best_dist:
                            best_dist = d
                            best_run  = run

            if best_run is not None:
                best_run["connected_devices"].append({
                    "handle":   bh,
                    "category": category or "UNKNOWN",
                    "subtype":  subtype,
                    "name":     str(
                        block.get("effective_name") or
                        block.get("block_name") or ""
                    ),
                })
                device_graph[bh] = best_run["run_id"]

        _log.debug(
            "[ElecTopology] 디바이스 연결 완료: %d개 (조명/스위치/콘센트 등)",
            len(device_graph),
        )

        # ── 노이즈 회로 제거 ──────────────────────────────────────────────
        noise_handles: set[str] = set()
        for run in circuit_runs:
            if len(run["handles"]) == 1 and run["total_length_mm"] < _NOISE_LINE_MAX_MM:
                noise_handles.update(run["handles"])

        clean_runs = [
            r for r in circuit_runs
            if not (len(r["handles"]) == 1 and r["total_length_mm"] < _NOISE_LINE_MAX_MM)
        ]
        noise_removed = len(circuit_runs) - len(clean_runs)

        # ── dangling / 단선 감지 ──────────────────────────────────────────
        block_pts = [_pt(e, "insert_point", "position", "center") for e in blocks]
        block_pts = [p for p in block_pts if p]

        all_eps: list[dict] = []
        for i, line in enumerate(lines):
            h = str(line.get("handle") or "")
            if h in noise_handles:
                continue
            si, ti = eps_list[i]
            if si:
                all_eps.append({"handle": h, "side": "start", "x": si[0], "y": si[1]})
            if ti:
                all_eps.append({"handle": h, "side": "end",   "x": ti[0], "y": ti[1]})

        dangling: list[dict] = []
        for ep in all_eps:
            # 블록 근처 끝점은 연결된 것으로 간주
            if any(math.hypot(ep["x"] - bp[0], ep["y"] - bp[1]) <= blk_tol
                   for bp in block_pts):
                continue
            connected = any(
                ep["handle"] != other["handle"]
                and math.hypot(ep["x"] - other["x"], ep["y"] - other["y"]) <= self.tol
                for other in all_eps
            )
            if not connected:
                dangling.append(ep)

        break_max_raw = _BREAK_DETECT_MAX_MM / max(unit_factor, 1e-9)
        broken_segments: list[dict] = []
        reported: set[frozenset] = set()
        for i, a in enumerate(dangling):
            for b in dangling[i + 1:]:
                if a["handle"] == b["handle"]:
                    continue
                gap = math.hypot(a["x"] - b["x"], a["y"] - b["y"])
                if gap <= break_max_raw:
                    key = frozenset({a["handle"], b["handle"]})
                    if key in reported:
                        continue
                    reported.add(key)
                    broken_segments.append({
                        "handle_a": a["handle"], "side_a": a["side"],
                        "handle_b": b["handle"], "side_b": b["side"],
                        "gap_mm":   round(gap * unit_factor, 2),
                        "midpoint": {
                            "x": round((a["x"] + b["x"]) / 2, 4),
                            "y": round((a["y"] + b["y"]) / 2, 4),
                        },
                    })

        if broken_segments:
            _log.warning("[ElecTopology] 단선 감지: %d건", len(broken_segments))

        unconnected = sum(1 for r in clean_runs if not r["connected_panels"])
        total_devices = sum(len(r["connected_devices"]) for r in clean_runs)
        _log.info(
            "[ElecTopology] runs=%d noise_removed=%d unconnected=%d "
            "panels=%d devices=%d broken=%d virtual=%d",
            len(clean_runs), noise_removed, unconnected,
            len(panel_graph), total_devices, len(broken_segments), len(virtual_connections),
        )

        return {
            "circuit_runs":        clean_runs,
            "panel_graph":         panel_graph,
            "broken_segments":     broken_segments,
            "virtual_connections": virtual_connections,
            "dangling_endpoints":  dangling,
            "device_graph": device_graph,
            "summary": {
                "run_count":          len(clean_runs),
                "total_lines":        len(lines),
                "unconnected_wires":  unconnected,
                "panel_count":        len(panel_graph),
                "device_count":       len(device_graph),
                "broken_count":       len(broken_segments),
                "virtual_conn_count": len(virtual_connections),
                "noise_removed":      noise_removed,
                "unit_factor":        unit_factor,
            },
        }
