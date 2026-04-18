"""
File    : services/agents/electric/sub/mapping.py
Author  : 김지우
Create  : 2026-04-17
Description : CAD 원시 엔티티(Text, Block)를 가중치 스코어링 기반으로 매핑하고, 
              전력망 토폴로지와 부하 상태를 분석하는 에이전트
              
Modification History :
    - 2026-04-17 (김지우) : 초기 생성
    - 2026-04-18 (김지우) : 누락된 _merge_entities 및 _analyze_loads 메서드 구현 추가
    - 2026-04-19 (김지우) : _merge_entities 메서드 수정 (매핑 결과 구조 변경 대응)
"""

import math
import logging
from backend.services.agents.common.multi_object_mapper import auto_map_entities

logger = logging.getLogger(__name__)

class MappingAgent:
    def __init__(self):
        # 선 끝점과 기기 좌표 간의 최대 허용 오차
        self.connection_tolerance_mm = 100.0 

    async def execute(self, layout_data: dict) -> dict:
        try:
            texts = layout_data.get("texts", [])
            blocks = layout_data.get("blocks", [])
            lines = layout_data.get("lines", []) + layout_data.get("polylines", [])

            # 1. 텍스트 ↔ 블록 매핑
            mapped_results = await auto_map_entities(
                text_entities=texts,
                block_entities=blocks,
                ambiguity_threshold=15.0,
                domain_hint="전기"
            )
            
            # 2. 병합 로직 호출 (mapped_results 구조 맞춰서 전달)
            merged_equipments = self._merge_entities(texts, blocks, mapped_results)
            
            # 3. 연결 관계 그래프 생성
            connection_graph = self._trace_connections(merged_equipments, lines)
            
            # 4. 방향성 토폴로지 트리 및 부하 계산
            topology_map = self._build_directed_topology(merged_equipments, connection_graph)
            
            load_analysis = self._analyze_loads(merged_equipments, topology_map)

            return {
                "status": "SUCCESS",
                "topology": topology_map,
                "load_analysis": load_analysis,
                "raw_mapped_state": {eq.get("handle", "unknown"): eq for eq in merged_equipments}
            }
            
        except Exception as e:
            logger.error(f"MappingAgent 실행 오류: {str(e)}")
            return {"status": "ERROR", "reason": str(e)}

    def _merge_entities(self, texts: list, blocks: list, mapped_results: list) -> list:
        """
        도면의 텍스트와 블록을 매핑 결과를 바탕으로 하나의 엔티티로 병합합니다.
        """
        # 리스트 형태의 매핑 결과를 블록 ID를 키로 가지는 딕셔너리로 변환
        mapping_dict = {}
        for result in mapped_results:
            b_handle = result.get("block_handle")
            t_handle = result.get("text_handle")
            if b_handle not in mapping_dict:
                mapping_dict[b_handle] = []
            mapping_dict[b_handle].append(t_handle)

        merged_entities = []
        
        for block in blocks:
            block_id = block.get("handle") or block.get("id")
            
            entity = {
                "handle": block_id,
                "type": "equipment",
                "name": block.get("name", "Unknown"),
                "insert_point": block.get("insert_point", {}),
                "properties": {"labels": []}
            }
            
            # 변환한 mapping_dict를 사용하여 검색
            if block_id in mapping_dict:
                mapped_text_ids = mapping_dict[block_id]
                for text_entity in texts:
                    if (text_entity.get("handle") or text_entity.get("id")) in mapped_text_ids:
                        entity["properties"]["labels"].append(text_entity.get("text", ""))
                        
            merged_entities.append(entity)
            
        return merged_entities

    def _trace_connections(self, equipments: list, lines: list) -> dict:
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
            
            if eq1_handle and eq2_handle and eq1_handle != eq2_handle:
                graph[eq1_handle].add(eq2_handle)
                graph[eq2_handle].add(eq1_handle)
                
        return graph

    def _build_directed_topology(self, equipments: list, graph: dict) -> dict:
        topology = {}
        visited = set()
        
        panels = [eq for eq in equipments if "PANEL" in str(eq.get("name", "")).upper()]
        queue = [p.get("handle") for p in panels if p.get("handle")]
        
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

    def _analyze_loads(self, equipments: list, topology: dict) -> dict:
        analysis = {}
        for parent_id, data in topology.items():
            child_count = len(data.get("connected_children", []))
            analysis[parent_id] = {
                "total_load_kw": child_count * 1.0, 
                "status": "NORMAL" if child_count < 10 else "OVERLOAD"
            }
        return analysis