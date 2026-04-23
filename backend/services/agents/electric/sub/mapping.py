"""
File    : backend/services/agents/electric/sub/mapping.py
Description : DWG 추출 JSON을 설비(Equipment) 딕셔너리로 정규화. (electric_review_node.mapping_node)
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


class MappingAgent:
    """도면 엔티티 → equipments 맵. 토폴로지/부하 분석은 TopologyBuilder·_analyze_loads와 연동."""

    async def execute(self, raw_data: dict) -> Dict[str, Any]:
        entities = raw_data.get("entities") or []
        equipments: Dict[str, Any] = {}
        for i, e in enumerate(entities):
            if not isinstance(e, dict):
                continue
            h = e.get("handle") or e.get("id") or f"eq-{i}"
            key = str(h)
            name = e.get("name") or e.get("layer") or f"EQ-{key}"
            equipments[key] = {**e, "name": name, "handle": key}
        return {"equipments": equipments, "status": "ok"}

    def _analyze_loads(
        self,
        equipments: List[Dict[str, Any]],
        topology: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        unit test(test_electric_agent) 호환: 패널/하위 콘센트 부하 합산.
        topology: { node_id: { "connected_children": [...] }, ... }
        """
        by_id = {e["id"]: e for e in equipments if e.get("id")}

        def dfs_total(nid: str, seen: set[str]) -> float:
            if nid in seen:
                return 0.0
            seen.add(nid)
            base = float(by_id.get(nid, {}).get("load", 0) or 0)
            total = base
            node = topology.get(nid) or {}
            for ch in node.get("connected_children") or []:
                total += dfs_total(str(ch), seen)
            return total

        result: Dict[str, Any] = {}
        for e in equipments:
            eid = e.get("id")
            if not eid:
                continue
            cap = e.get("capacity", 0) or 0
            tl = dfs_total(str(eid), set())
            result[str(eid)] = {"total_load": tl, "capacity": cap}
        return result
