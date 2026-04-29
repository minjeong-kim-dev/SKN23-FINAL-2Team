"""
File    : backend/services/agents/piping/sub/topology.py
Author  : 송주엽
Create  : 2026-04-24
Description : CAD LINE 끝점 근접으로 배관 경로(pipe_run)를 구성하고,
              연결된 블록(밸브·장비)을 식별합니다.
              전기 에이전트 TopologyBuilder 패턴을 배관 도메인에 적용.

출력 스키마:
  pipe_runs: [
    {
      run_id         : int,
      handles        : [str, ...],          # 구성 LINE handle
      total_length   : float,               # 경로 총 길이 (도면 단위)
      total_length_mm: float,               # 경로 총 길이 (mm 정규화)
      connected_blocks: [str, ...],         # 끝점 근체 BLOCK handle
      material       : str,                 # 구성 엔티티에서 추론 (GAS 등)
      diameter_mm    : float,
    }, ...
  ]
  equipment_graph : {block_handle: [연결된 block_handle, ...]}
  summary : {run_count, total_lines, unconnected_lines, block_count, unit_factor}

Modification History :
    - 2026-04-29 (송주엽) : unit_factor 파라미터 추가, total_length_mm 출력
"""
from __future__ import annotations

import logging
import math
from collections import defaultdict
from typing import Any

_log = logging.getLogger(__name__)

_CONN_TOL = 50.0          # 끝점 허용 오차 (mm 단위 도면 좌표)
_BLOCK_CONN_TOL_MUL = 3   # 블록-끝점 허용 오차 배율 (파이프보다 여유 있게)
_MAX_LINES = 2000         # 초과 시 경고 후 첫 N개만 처리

_LINE_RAW  = frozenset({"LINE", "ARC", "POLYLINE", "LWPOLYLINE", "SPLINE"})
_BLOCK_RAW = frozenset({"INSERT", "BLOCK"})


# ── 좌표 헬퍼 ────────────────────────────────────────────────────────────────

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


def _endpoints(e: dict) -> tuple[tuple[float, float] | None, tuple[float, float] | None]:
    """LINE / POLYLINE 엔티티에서 (시작점, 끝점) 추출."""
    rt = str(e.get("raw_type") or "").upper()
    if rt in ("POLYLINE", "LWPOLYLINE"):
        vs = e.get("vertices") or []
        if len(vs) >= 2:
            try:
                return (float(vs[0]["x"]), float(vs[0]["y"])), (float(vs[-1]["x"]), float(vs[-1]["y"]))
            except (KeyError, TypeError, ValueError):
                pass
    return _pt(e, "start"), _pt(e, "end")


# ── 공간 그리드 인덱스 (O(n²) → O(n·k) 최적화) ─────────────────────────────

def _build_grid(eps: dict[str, tuple]) -> dict[tuple[int, int], list[str]]:
    cell = _CONN_TOL * 2
    grid: dict[tuple[int, int], list[str]] = defaultdict(list)
    for h, (s, e) in eps.items():
        for pt in (s, e):
            if pt:
                grid[(int(pt[0] // cell), int(pt[1] // cell))].append(h)
    return dict(grid)


def _grid_candidates(h: str, eps: dict, grid: dict) -> set[str]:
    cell = _CONN_TOL * 2
    result: set[str] = set()
    for pt in eps[h]:
        if pt:
            cx, cy = int(pt[0] // cell), int(pt[1] // cell)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    result.update(grid.get((cx + dx, cy + dy), []))
    result.discard(h)
    return result


# ── Union-Find ────────────────────────────────────────────────────────────────

class _UF:
    def __init__(self, items):
        self.p = {x: x for x in items}

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, x, y):
        self.p[self.find(x)] = self.find(y)

    def groups(self) -> dict[str, list[str]]:
        g: dict[str, list[str]] = defaultdict(list)
        for x in self.p:
            g[self.find(x)].append(x)
        return dict(g)


# ── 메인 클래스 ───────────────────────────────────────────────────────────────

class PipeTopologyBuilder:
    """
    LINE 끝점 근접(tolerance mm)으로 배관 경로(pipe_run)를 구성합니다.
    전기 에이전트 TopologyBuilder의 배관 버전.
    """

    def __init__(self, tolerance: float = _CONN_TOL):
        self.tol = tolerance

    def build(self, elements: list[dict], unit_factor: float = 1.0) -> dict[str, Any]:
        """
        Args:
            unit_factor: drawing_unit -> mm 변환 계수 (workflow_handler에서 주입)
                         total_length_mm = total_length * unit_factor
        """
        lines  = [e for e in elements if str(e.get("raw_type") or "").upper() in _LINE_RAW  and e.get("handle")]
        blocks = [e for e in elements if str(e.get("raw_type") or "").upper() in _BLOCK_RAW and e.get("handle")]

        if not lines:
            return {
                "pipe_runs": [],
                "equipment_graph": {},
                "summary": {"run_count": 0, "total_lines": 0, "unconnected_lines": 0, "block_count": len(blocks)},
            }

        if len(lines) > _MAX_LINES:
            _log.warning("[PipeTopology] 대형 도면 %d lines > %d 상한 → 첫 %d개만 처리", len(lines), _MAX_LINES, _MAX_LINES)
            lines = lines[:_MAX_LINES]

        hs   = [e["handle"] for e in lines]
        eps  = {e["handle"]: _endpoints(e) for e in lines}
        grid = _build_grid(eps)
        adj: dict[str, set[str]] = {h: set() for h in hs}

        # 끝점 근접 LINE-LINE 연결 (그리드 최적화)
        for ha in hs:
            sa, ea = eps[ha]
            pts_a = [p for p in (sa, ea) if p]
            if not pts_a:
                continue
            for hb in _grid_candidates(ha, eps, grid):
                if hb <= ha:          # 중복 방지
                    continue
                sb, eb = eps[hb]
                pts_b = [p for p in (sb, eb) if p]
                if any(_dist(pa, pb) <= self.tol for pa in pts_a for pb in pts_b):
                    adj[ha].add(hb)
                    adj[hb].add(ha)

        # 연결 성분 → pipe_run
        uf = _UF(hs)
        for h, nbs in adj.items():
            for nb in nbs:
                uf.union(h, nb)

        el_map = {e["handle"]: e for e in elements if e.get("handle")}
        pipe_runs: list[dict] = []
        line_to_run: dict[str, int] = {}

        for run_id, members in enumerate(uf.groups().values()):
            for h in members:
                line_to_run[h] = run_id
            total_len = sum(
                _dist(*eps[h]) if all(eps[h]) else 0.0
                for h in members
            )
            mat = next(
                (el_map[h].get("material") for h in members
                 if el_map.get(h, {}).get("material") not in (None, "UNKNOWN")),
                "UNKNOWN",
            )
            dia = next(
                (el_map[h].get("diameter_mm", 0) for h in members
                 if el_map.get(h, {}).get("diameter_mm", 0) > 0),
                0.0,
            )
            pipe_runs.append({
                "run_id":           run_id,
                "handles":          members,
                "total_length":     round(total_len, 2),
                "total_length_mm":  round(total_len * unit_factor, 2),  # mm 정규화
                "connected_blocks": [],
                "material":         mat,
                "diameter_mm":      dia,
            })

        # 블록-run 연결: 블록 insert_point와 LINE 끝점 근접
        blk_tol = self.tol * _BLOCK_CONN_TOL_MUL
        for b in blocks:
            bh = b["handle"]
            bp = _pt(b, "position", "insert_point")
            if not bp:
                continue
            for lh in hs:
                sa, ea = eps[lh]
                if any(p and _dist(bp, p) <= blk_tol for p in (sa, ea)):
                    rid = line_to_run.get(lh)
                    if rid is not None and bh not in pipe_runs[rid]["connected_blocks"]:
                        pipe_runs[rid]["connected_blocks"].append(bh)

        # 블록 간 연결 그래프 (같은 run에 연결된 블록끼리)
        eq_graph: dict[str, list[str]] = {b["handle"]: [] for b in blocks}
        for run in pipe_runs:
            cb = run["connected_blocks"]
            for i, bh in enumerate(cb):
                for obh in cb[i + 1:]:
                    if obh not in eq_graph.get(bh, []):
                        eq_graph.setdefault(bh, []).append(obh)
                    if bh not in eq_graph.get(obh, []):
                        eq_graph.setdefault(obh, []).append(bh)

        unconn = sum(1 for h in hs if not adj[h])
        _log.info(
            "[PipeTopology] runs=%d lines=%d unconnected=%d blocks=%d",
            len(pipe_runs), len(lines), unconn, len(blocks),
        )
        return {
            "pipe_runs":       pipe_runs,
            "equipment_graph": eq_graph,
            "summary": {
                "run_count":         len(pipe_runs),
                "total_lines":       len(lines),
                "unconnected_lines": unconn,
                "block_count":       len(blocks),
                "unit_factor":       unit_factor,
            },
        }
