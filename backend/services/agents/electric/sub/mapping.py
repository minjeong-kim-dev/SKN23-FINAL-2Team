"""
File    : services/agents/electric/sub/mapping.py
Author  : 김지우
Create  : 2026-04-17
Description : CAD 원시 엔티티(Text, Block)를 가중치 스코어링 기반으로 매핑하고, 
              전력망 토폴로지와 부하 상태를 분석하는 에이전트
"""
import math
import logging
from backend.services.agents.common.multi_object_mapper import auto_map_entities

logger = logging.getLogger(__name__)

class MappingAgent:
    def __init__(self):
        # 선 끝점과 기기 좌표 간의 최대 허용 오차 (도면 스케일에 따라 조정 필요)
        self.connection_tolerance_mm = 100.0 

    async def execute(self, layout_data: dict) -> dict:
        try:
            texts = layout_data.get("texts", [])
            blocks = layout_data.get("blocks", [])
            lines = layout_data.get("lines", []) + layout_data.get("polylines", [])

            # 1. 텍스트 ↔ 블록 매핑 (회로 번호, 기기명 매핑)
            mapped_results = await auto_map_entities(
                text_entities=texts,
                block_entities=blocks,
                ambiguity_threshold=15.0,
                domain_hint="전기"
            )
            merged_equipments = self._merge_entities(texts, blocks, mapped_results)
            
            # 2. 기하학적 선(Line) 추적을 통한 연결 관계 그래프 생성 (C# 의존성 제거)
            connection_graph = self._trace_connections(merged_equipments, lines)
            
            # 3. 방향성 토폴로지 트리 및 부하 계산
            topology_map = self._build_directed_topology(merged_equipments, connection_graph)
            load_analysis = self._analyze_loads(merged_equipments, topology_map)

            return {
                "status": "SUCCESS",
                "topology": topology_map,
                "load_analysis": load_analysis,
                "raw_mapped_state": {eq.get("handle"): eq for eq in merged_equipments}
            }
            
        except Exception as e:
            logger.error(f"MappingAgent 실행 오류: {str(e)}")
            return {"status": "ERROR", "reason": str(e)}

    def _trace_connections(self, equipments: list, lines: list) -> dict:
        """선(Line/Polyline)의 양 끝점을 계산하여 기기 간의 무방향 연결 그래프를 만듭니다."""
        graph = {eq["handle"]: set() for eq in equipments}
        
        def find_closest_equipment(point, max_dist):
            closest_eq = None
            min_d = float('inf')
            for eq in equipments:
                eq_pos = eq.get("insert_point", {})
                dist = math.hypot(point.get("x", 0) - eq_pos.get("x", 0), 
                                  point.get("y", 0) - eq_pos.get("y", 0))
                if dist < min_d and dist <= max_dist:
                    min_d = dist
                    closest_eq = eq["handle"]
            return closest_eq

        for line in lines:
            # Line 데이터에서 양 끝점 추출 (Polyline일 경우 시작점과 끝점)
            start_pt = line.get("start_point") or line.get("vertices", [{}])[0]
            end_pt = line.get("end_point") or line.get("vertices", [{}])[-1]
            
            eq1_handle = find_closest_equipment(start_pt, self.connection_tolerance_mm)
            eq2_handle = find_closest_equipment(end_pt, self.connection_tolerance_mm)
            
            # 두 기기가 선으로 연결되어 있다면 그래프 간선 추가
            if eq1_handle and eq2_handle and eq1_handle != eq2_handle:
                graph[eq1_handle].add(eq2_handle)
                graph[eq2_handle].add(eq1_handle)
                
        return graph

    def _build_directed_topology(self, equipments: list, graph: dict) -> dict:
        """무방향 그래프에서 분전반(Panel)을 시작으로 BFS 탐색하여 부모-자식 트리를 만듭니다."""
        topology = {}
        visited = set()
        
        # 도면 내의 메인 소스(분전반 등) 찾기 - 이름이나 레이어로 판별
        panels = [eq for eq in equipments if "PANEL" in str(eq.get("name", "")).upper()]
        
        # BFS 탐색용 큐
        queue = [p["handle"] for p in panels]
        
        while queue:
            current = queue.pop(0)
            if current in visited:
                continue
            visited.add(current)
            
            if current not in topology:
                topology[current] = {"connected_children": []}
                
            for neighbor in graph.get(current, []):
                if neighbor not in visited:
                    # current가 부모, neighbor가 자식이 됨
                    topology[current]["connected_children"].append(neighbor)
                    queue.append(neighbor)
                    
        return topology