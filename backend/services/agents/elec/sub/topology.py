"""
File    : backend/services/agents/elec/sub/topology.py
Author  : 김지우
Create  : 2026-04-24
Description : CAD LINE/WIRE 끝점 근접으로 전기 회로 경로(circuit_run)를 구성하고
              연결된 분전반·기기를 식별합니다.
              배관 PipeTopologyBuilder 패턴을 전기 도메인에 적용.

출력 스키마:
  circuit_runs: [
    {
      run_id       : int,
      handles      : [str, ...],           # 구성 LINE handle
      total_length : float,
      voltage      : float,                # 회로 전압 (V)
      cable_sqmm   : float,                # 전선 굵기 (SQ)
      connected_panels: [str, ...]         # 연결된 분전반 handle
    }, ...
  ]
  panel_graph : {panel_handle: [연결된 device_handle, ...]}
  summary     : {run_count, total_lines, unconnected_wires, panel_count}
"""
from __future__ import annotations

import logging
import math
from collections import defaultdict
from typing import Any

_log = logging.getLogger(__name__)

_CONN_TOL = 50.0
_BLOCK_CONN_TOL_MUL = 3
_MAX_LINES = 2000

_LINE_RAW  = frozenset({"LINE", "ARC", "POLYLINE", "LWPOLYLINE", "SPLINE"})
_BLOCK_RAW = frozenset({"INSERT", "BLOCK"})
_PANEL_PREFIXES = ("PNL", "MCC", "CB", "MCB", "MCCB", "SW", "TR")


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
    rt = str(e.get("raw_type") or "").upper()
    if rt in ("POLYLINE", "LWPOLYLINE"):
        pts = e.get("points") or []
        if len(pts) >= 2:
            try:
                s = (float(pts[0]["x"]), float(pts[0]["y"]))
                t = (float(pts[-1]["x"]), float(pts[-1]["y"]))
                return s, t
            except (KeyError, TypeError, ValueError):
                pass
    s = _pt(e, "start_point", "start", "position", "center")
    t = _pt(e, "end_point", "end")
    return s, t


class ElecTopologyBuilder:
    """전기 도면 회로 경로 및 분전반 연결 그래프 구성."""

    def build(self, elements: list[dict]) -> dict:
        lines  = [e for e in elements if str(e.get("raw_type") or "").upper() in _LINE_RAW]
        blocks = [e for e in elements if str(e.get("raw_type") or "").upper() in _BLOCK_RAW]

        if len(lines) > _MAX_LINES:
            _log.warning("[ElecTopology] LINE %d개 초과 — 앞 %d개만 처리", len(lines), _MAX_LINES)
            lines = lines[:_MAX_LINES]

        # Union-Find로 연결 그룹 구성
        parent = list(range(len(lines)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        def union(i, j):
            pi, pj = find(i), find(j)
            if pi != pj:
                parent[pi] = pj

        ep_cache: dict[int, tuple] = {}
        for i, line in enumerate(lines):
            ep_cache[i] = _endpoints(line)

        for i in range(len(lines)):
            si, ti = ep_cache[i]
            if not si and not ti:
                continue
            for j in range(i + 1, len(lines)):
                sj, tj = ep_cache[j]
                pts_i = [p for p in (si, ti) if p]
                pts_j = [p for p in (sj, tj) if p]
                for pi in pts_i:
                    for pj in pts_j:
                        if _dist(pi, pj) <= _CONN_TOL:
                            union(i, j)

        # 그룹별 circuit_run 구성
        groups: dict[int, list[int]] = defaultdict(list)
        for i in range(len(lines)):
            groups[find(i)].append(i)

        circuit_runs = []
        for run_id, (_, idxs) in enumerate(groups.items()):
            group_lines = [lines[i] for i in idxs]
            handles = [str(e.get("handle") or "") for e in group_lines]
            total_length = sum(float(e.get("length") or 0) for e in group_lines)
            voltages = [float(e.get("voltage") or 0) for e in group_lines if e.get("voltage")]
            sqmms = [float(e.get("cable_sqmm") or 0) for e in group_lines if e.get("cable_sqmm")]
            circuit_runs.append({
                "run_id": run_id,
                "handles": handles,
                "total_length": round(total_length, 2),
                "voltage": voltages[0] if voltages else 0.0,
                "cable_sqmm": sqmms[0] if sqmms else 0.0,
                "connected_panels": [],
            })

        # 분전반-회로 연결
        panel_graph: dict[str, list[str]] = {}
        for block in blocks:
            bh = str(block.get("handle") or "")
            bn = str(block.get("block_name") or block.get("standard_name") or "").upper()
            is_panel = any(bn.startswith(p) for p in _PANEL_PREFIXES)
            if not is_panel:
                continue
            bc = _pt(block, "center", "position", "insert_point")
            if not bc:
                continue
            panel_graph[bh] = []
            tol = _CONN_TOL * _BLOCK_CONN_TOL_MUL
            for run in circuit_runs:
                for hi in run["handles"]:
                    line_e = next((e for e in lines if str(e.get("handle") or "") == hi), None)
                    if not line_e:
                        continue
                    for ep in filter(None, _endpoints(line_e)):
                        if _dist(bc, ep) <= tol:
                            run["connected_panels"].append(bh)
                            panel_graph[bh].append(hi)
                            break

        unconnected = sum(1 for r in circuit_runs if not r["connected_panels"])
        _log.info(
            "[ElecTopology] circuit_runs=%d unconnected=%d panels=%d",
            len(circuit_runs), unconnected, len(panel_graph),
        )
        return {
            "circuit_runs": circuit_runs,
            "panel_graph": panel_graph,
            "summary": {
                "run_count": len(circuit_runs),
                "total_lines": len(lines),
                "unconnected_wires": unconnected,
                "panel_count": len(panel_graph),
            },
        }
