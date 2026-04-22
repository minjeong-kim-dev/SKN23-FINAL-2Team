"""
File    : backend/services/agents/electric/sub/topology.py
Author  : 김지우
Description : CAD 객체 좌표를 기반으로 물리적 연결 관계(무방향) 및 전력 위계(방향성) 구축
"""
import math
import logging
from typing import Dict, Any, List

logger = logging.getLogger(__name__)

class TopologyBuilder:
    def __init__(self):
        # 선 끝점과 기기 좌표 간의 최대 허용 오차 (mm)
        self.connection_tolerance_mm = 100.0 

    def execute(self, equipments_dict: Dict[str, Any], raw_lines: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        S3에서 가져온 도면 객체를 바탕으로 전기적 계통도를 생성합니다.
        """
        try:
            equipments_list = list(equipments_dict.values())
            
            # 1. 무방향 연결 탐색 (어떤 기기들이 물리적으로 연결되어 있는가)
            undirected_graph = self._trace_connections(equipments_list, raw_lines)
            
            # 2. 전력 흐름 기반 방향성 트리를 구축 (분전반 -> 부하)
            directed_topology = self._build_directed_topology(equipments_list, undirected_graph)
            
            # 3. 각 노드별 하위 부하량 분석
            load_analysis = self._analyze_loads(directed_topology)
            
            return {
                "status": "SUCCESS",
                "topology_tree": directed_topology,
                "load_analysis": load_analysis
            }
        except Exception as e:
            logger.error(f"[Topology] Build failed: {str(e)}")
            return {"status": "ERROR", "reason": str(e)}

    def _trace_connections(self, equipments: list, lines: list) -> dict:
        graph = {eq.get("handle"): set() for eq in equipments if eq.get("handle")}
        
        def find_closest_equipment(point, max_dist):
            closest_eq = None
            min_d = float('inf')
            for eq in equipments:
                eq_pos = eq.get("insert_point", {})
                if not eq_pos: continue
                
                dist = math.hypot(point.get("x", 0) - eq_pos.get("x", 0), 
                                  point.get("y", 0) - eq_pos.get("y", 0))
                if dist < min_d and dist <= max_dist:
                    min_d = dist
                    closest_eq = eq.get("handle")
            return closest_eq

        for line in lines:
            # Polyline 또는 Line의 시작점과 끝점
            start_pt = line.get("start_point") or line.get("vertices", [{}])[0]
            end_pt = line.get("end_point") or line.get("vertices", [{}])[-1]
            
            eq1_handle = find_closest_equipment(start_pt, self.connection_tolerance_mm)
            eq2_handle = find_closest_equipment(end_pt, self.connection_tolerance_mm)
            
            if eq1_handle and eq2_handle and eq1_handle != eq2_handle:
                graph[eq1_handle].add(eq2_handle)
                graph[eq2_handle].add(eq1_handle)
                
        return {k: list(v) for k, v in graph.items()} # JSON 직렬화를 위해 set을 list로 변환

    def _build_directed_topology(self, equipments: list, graph: dict) -> dict:
        topology = {}
        visited = set()
        
        # 전력의 시작점 (PANEL 검색)
        panels = [eq for eq in equipments if "PANEL" in str(eq.get("name", "")).upper()]
        
        if not panels and equipments and graph:
            # 명시적인 판넬이 없으면 연결이 가장 많은 허브 노드를 루트로 임시 지정
            root_handle = max(graph, key=lambda k: len(graph[k]))
            queue = [root_handle]
        else:
            queue = [p.get("handle") for p in panels if p.get("handle")]
        
        # BFS 탐색
        while queue:
            current = queue.pop(0)
            if current in visited:
                continue
            visited.add(current)
            
            if current not in topology:
                topology[current] = {"connected_children": []}
                
            for neighbor in graph.get(current, []):
                if neighbor not in visited:
                    topology[current]["connected_children"].append(neighbor)
                    queue.append(neighbor)
                    
        return topology

    def _analyze_loads(self, topology: dict) -> dict:
        analysis = {}
        for parent_id, data in topology.items():
            children = data.get("connected_children", [])
            analysis[parent_id] = {
                "child_count": len(children),
                "status": "NORMAL" if len(children) <= 10 else "OVERLOAD_WARNING"
            }
        return analysis