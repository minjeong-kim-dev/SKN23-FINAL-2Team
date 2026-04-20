"""
File    : services/agents/electric/sub/topology.py
Author  : 김지우
Description : 매핑된 설비(Equipment) 객체와 CAD 선형(Line) 데이터를 바탕으로
              장비 간의 물리적 연결 관계와 전력 위계(Topology)를 구축하는 모듈.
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
        1. 선 데이터를 기반으로 무방향 연결 그래프 생성
        2. 분전반(Panel)을 시작으로 방향성 트리(Topology) 구축
        3. 하위 부하(Load) 계산
        """
        try:
            equipments_list = list(equipments_dict.values())
            
            # 1. 무방향 연결 탐색 (누가 누구랑 선으로 이어져 있나)
            undirected_graph = self._trace_connections(equipments_list, raw_lines)
            
            # 2. 전력 흐름(위계) 기반의 방향성 토폴로지 구축
            directed_topology = self._build_directed_topology(equipments_list, undirected_graph)
            
            # 3. 부하(Load) 분석
            load_analysis = self._analyze_loads(directed_topology)
            
            return {
                "status": "SUCCESS",
                "topology_tree": directed_topology,
                "load_analysis": load_analysis
            }
        except Exception as e:
            logger.error(f"TopologyBuilder 실행 오류: {str(e)}")
            return {"status": "ERROR", "reason": str(e)}

    def _trace_connections(self, equipments: list, lines: list) -> dict:
        """좌표를 비교하여 기기들을 잇는 선을 찾아 무방향 그래프를 생성합니다."""
        graph = {eq["handle"]: set() for eq in equipments if "handle" in eq}
        
        def find_closest_equipment(point, max_dist):
            closest_eq = None
            min_d = float('inf')
            for eq in equipments:
                eq_pos = eq.get("insert_point", {})
                dist = math.hypot(point.get("x", 0) - eq_pos.get("x", 0), 
                                  point.get("y", 0) - eq_pos.get("y", 0))
                if dist < min_d and dist <= max_dist:
                    min_d = dist
                    closest_eq = eq.get("handle")
            return closest_eq

        for line in lines:
            start_pt = line.get("start_point") or line.get("vertices", [{}])[0]
            end_pt = line.get("end_point") or line.get("vertices", [{}])[-1]
            
            eq1_handle = find_closest_equipment(start_pt, self.connection_tolerance_mm)
            eq2_handle = find_closest_equipment(end_pt, self.connection_tolerance_mm)
            
            # 양 끝에 기기가 있고 서로 다른 기기일 때만 연결
            if eq1_handle and eq2_handle and eq1_handle != eq2_handle:
                graph[eq1_handle].add(eq2_handle)
                graph[eq2_handle].add(eq1_handle)
                
        return graph

    def _build_directed_topology(self, equipments: list, graph: dict) -> dict:
        """
        분전반(PANEL)을 루트 노드로 하여 전기가 흘러가는 방향(상위->하위) 트리를 만듭니다.
        """
        topology = {}
        visited = set()
        
        # 전력의 시작점 찾기 (이름에 PANEL, 배전반 등이 포함된 객체)
        panels = [eq for eq in equipments if "PANEL" in str(eq.get("name", "")).upper() or "분전" in str(eq.get("properties", {}).get("labels", []))]
        
        # 만약 명시적인 판넬이 없다면, 연결이 가장 많은 노드를 임시 루트로 삼음 (Fallback)
        if not panels and equipments:
            root_handle = max(graph, key=lambda k: len(graph[k]))
            queue = [root_handle]
        else:
            queue = [p.get("handle") for p in panels if p.get("handle")]
        
        # BFS (너비 우선 탐색)로 트리 구축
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
        """토폴로지 트리를 기반으로 각 분기점의 부하(개수/용량)를 계산합니다."""
        analysis = {}
        for parent_id, data in topology.items():
            children = data.get("connected_children", [])
            child_count = len(children)
            
            # (추후 고도화 시, child 장비의 spec_value(예: 30W)를 합산하는 로직으로 발전 가능)
            total_load = child_count * 1.0 
            
            analysis[parent_id] = {
                "child_count": child_count,
                "total_estimated_load": total_load,
                "status": "NORMAL" if child_count <= 10 else "OVERLOAD_WARNING"
            }
        return analysis