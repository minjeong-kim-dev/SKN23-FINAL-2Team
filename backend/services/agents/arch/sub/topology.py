"""
File    : backend/services/agents/arch/sub/topology.py
Author  : 김다빈
Create  : 2026-04-24
Description : 건축 도면에서 벽체 폐합으로 공간 폴리곤을 구성하고
              인접 공간 그래프와 방화구획 존을 추출합니다.

출력 스키마:
  spaces: [
    {
      space_id       : int,
      boundary_handles: [str, ...],        # 경계 벽체 handle
      area_sqm       : float,
      room_type      : str                 # "ROOM" | "CORRIDOR" | "STAIR" | "SHAFT" | "UNKNOWN"
    }, ...
  ]
  adjacency_graph : {space_id_str: [adjacent_space_id_str, ...]}
  fire_zones      : [{zone_id, space_ids, total_area_sqm}]
  summary         : {space_count, total_area_sqm, fire_zone_count}
"""
from __future__ import annotations

import logging
import math
from collections import defaultdict
from typing import Any

_log = logging.getLogger(__name__)

_CONN_TOL = 100.0            # 벽체 끝점 연결 허용 오차 (mm)
_AREA_UNIT_SQ = 1_000_000.0  # mm² → m² 변환
_FIRE_ZONE_AREA_MAX = 3000.0  # 방화구획 최대 면적 (m², 건축법 시행령 기준)

_WALL_TYPES = frozenset({"LINE", "POLYLINE", "LWPOLYLINE", "ARC"})
_BLOCK_TYPES = frozenset({"INSERT", "BLOCK"})

_CORRIDOR_KEYWORDS = ("COR", "HALL", "복도", "홀")
_STAIR_KEYWORDS    = ("STR", "STAIR", "계단")
_SHAFT_KEYWORDS    = ("SH", "SHAFT", "ELV", "엘리베이터", "샤프트")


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


def _endpoints(e: dict):
    rt = str(e.get("raw_type") or "").upper()
    if rt in ("POLYLINE", "LWPOLYLINE"):
        pts = e.get("points") or []
        if len(pts) >= 2:
            try:
                return (float(pts[0]["x"]), float(pts[0]["y"])), (float(pts[-1]["x"]), float(pts[-1]["y"]))
            except (KeyError, TypeError, ValueError):
                pass
    return _pt(e, "start_point", "start", "position"), _pt(e, "end_point", "end")


def _classify_room(block_name: str) -> str:
    bn = block_name.upper()
    if any(k.upper() in bn for k in _CORRIDOR_KEYWORDS):
        return "CORRIDOR"
    if any(k.upper() in bn for k in _STAIR_KEYWORDS):
        return "STAIR"
    if any(k.upper() in bn for k in _SHAFT_KEYWORDS):
        return "SHAFT"
    return "ROOM"


class ArchTopologyBuilder:
    """건축 도면 공간 위상 분석 — 벽체 폐합 그룹 → 공간 구성."""

    def build(self, elements: list[dict]) -> dict:
        walls  = [e for e in elements if str(e.get("raw_type") or "").upper() in _WALL_TYPES]
        blocks = [e for e in elements if str(e.get("raw_type") or "").upper() in _BLOCK_TYPES]

        # Union-Find로 벽체 연결 그룹 구성
        parent = list(range(len(walls)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        def union(i, j):
            pi, pj = find(i), find(j)
            if pi != pj:
                parent[pi] = pj

        ep_cache = {i: _endpoints(walls[i]) for i in range(len(walls))}
        for i in range(len(walls)):
            si, ti = ep_cache[i]
            for j in range(i + 1, len(walls)):
                sj, tj = ep_cache[j]
                for pi_pt in filter(None, (si, ti)):
                    for pj_pt in filter(None, (sj, tj)):
                        if _dist(pi_pt, pj_pt) <= _CONN_TOL:
                            union(i, j)

        groups: dict[int, list[int]] = defaultdict(list)
        for i in range(len(walls)):
            groups[find(i)].append(i)

        # 그룹 → 공간
        spaces = []
        for space_id, (_, idxs) in enumerate(groups.items()):
            group_walls = [walls[i] for i in idxs]
            handles = [str(w.get("handle") or "") for w in group_walls]
            area_sqm = self._estimate_area(group_walls)
            # 공간 타입: 블록 이름에서 추론
            room_type = "UNKNOWN"
            for b in blocks:
                bc = _pt(b, "center", "position", "insert_point")
                if bc and self._is_point_in_group(bc, group_walls):
                    bn = str(b.get("block_name") or b.get("standard_name") or "")
                    room_type = _classify_room(bn)
                    break
            if room_type == "UNKNOWN" and area_sqm > 0:
                room_type = "ROOM"
            spaces.append({
                "space_id": space_id,
                "boundary_handles": handles,
                "area_sqm": round(area_sqm, 2),
                "room_type": room_type,
            })

        # 인접 그래프 (경계 공유 여부)
        adjacency_graph: dict[str, list[str]] = {str(s["space_id"]): [] for s in spaces}
        handle_to_space: dict[str, int] = {}
        for s in spaces:
            for h in s["boundary_handles"]:
                handle_to_space[h] = s["space_id"]

        for s in spaces:
            for h in s["boundary_handles"]:
                other = handle_to_space.get(h)
                if other is not None and other != s["space_id"]:
                    sid = str(s["space_id"])
                    oid = str(other)
                    if oid not in adjacency_graph[sid]:
                        adjacency_graph[sid].append(oid)

        # 방화구획 (면적 합산 기준 단순 그룹)
        fire_zones = self._build_fire_zones(spaces)
        total_area = sum(s["area_sqm"] for s in spaces)

        _log.info(
            "[ArchTopology] spaces=%d total_area=%.1f sqm fire_zones=%d",
            len(spaces), total_area, len(fire_zones),
        )
        return {
            "spaces": spaces,
            "adjacency_graph": adjacency_graph,
            "fire_zones": fire_zones,
            "summary": {
                "space_count": len(spaces),
                "total_area_sqm": round(total_area, 2),
                "fire_zone_count": len(fire_zones),
            },
        }

    def _estimate_area(self, walls: list[dict]) -> float:
        """벽체 끝점들로 형성된 다각형 면적 추정 (Shoelace 공식)."""
        pts = []
        for w in walls:
            for ep in filter(None, _endpoints(w)):
                pts.append(ep)
        if len(pts) < 3:
            return 0.0
        # 중복 제거
        seen = set()
        unique = []
        for p in pts:
            k = (round(p[0]), round(p[1]))
            if k not in seen:
                seen.add(k)
                unique.append(p)
        if len(unique) < 3:
            return 0.0
        n = len(unique)
        area = 0.0
        for i in range(n):
            j = (i + 1) % n
            area += unique[i][0] * unique[j][1]
            area -= unique[j][0] * unique[i][1]
        return abs(area) / 2.0 / _AREA_UNIT_SQ

    def _is_point_in_group(self, pt: tuple[float, float], walls: list[dict]) -> bool:
        """점이 벽체 그룹의 bbox 내에 있는지 단순 확인."""
        xs = []
        ys = []
        for w in walls:
            for ep in filter(None, _endpoints(w)):
                xs.append(ep[0])
                ys.append(ep[1])
        if not xs:
            return False
        return min(xs) <= pt[0] <= max(xs) and min(ys) <= pt[1] <= max(ys)

    def _build_fire_zones(self, spaces: list[dict]) -> list[dict]:
        """방화구획 최대 면적 기준으로 공간 그룹화."""
        zones = []
        used = [False] * len(spaces)
        zone_id = 0
        for i, s in enumerate(spaces):
            if used[i]:
                continue
            group = [s["space_id"]]
            used[i] = True
            cumul = s["area_sqm"]
            for j, s2 in enumerate(spaces):
                if used[j]:
                    continue
                if cumul + s2["area_sqm"] <= _FIRE_ZONE_AREA_MAX:
                    group.append(s2["space_id"])
                    used[j] = True
                    cumul += s2["area_sqm"]
            zones.append({
                "zone_id": zone_id,
                "space_ids": group,
                "total_area_sqm": round(cumul, 2),
            })
            zone_id += 1
        return zones
