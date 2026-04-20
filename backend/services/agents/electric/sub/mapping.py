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
    - 2026-04-20 (김지우) : CAD 원시 엔티티(Text, Block)를 가중치 스코어링 기반으로 매핑하여
              통합된 설비(Equipment) 객체 목록을 생성하는 에이전트.
"""

import logging
from backend.services.agents.common.multi_object_mapper import auto_map_entities

logger = logging.getLogger(__name__)

class MappingAgent:
    def __init__(self):
        pass

    async def execute(self, layout_data: dict) -> dict:
        try:
            texts = layout_data.get("texts", [])
            blocks = layout_data.get("blocks", [])

            # 1. 공통 모듈을 활용한 텍스트 ↔ 블록 정밀 매핑 (LLM Fallback 포함)
            mapped_results = await auto_map_entities(
                text_entities=texts,
                block_entities=blocks,
                ambiguity_threshold=15.0,
                domain_hint="전기"
            )
            
            # 2. 매핑 결과를 바탕으로 통합 엔티티 병합
            merged_equipments = self._merge_entities(texts, blocks, mapped_results)
            
            # ID를 키로 하는 딕셔너리로 변환하여 반환 (이후 O(1) 검색을 위해)
            equipments_dict = {eq.get("handle", f"unknown_{i}"): eq for i, eq in enumerate(merged_equipments)}

            return {
                "status": "SUCCESS",
                "equipments": equipments_dict
            }
            
        except Exception as e:
            logger.error(f"MappingAgent 실행 오류: {str(e)}")
            return {"status": "ERROR", "reason": str(e)}

    def _merge_entities(self, texts: list, blocks: list, mapped_results: list) -> list:
        """도면의 텍스트와 블록을 매핑 결과를 바탕으로 하나의 엔티티로 병합합니다."""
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
            
            # 파이썬 로직 후반부 분석을 위한 통합 스키마 구성
            entity = {
                "handle": block_id,
                "type": "equipment",
                "name": block.get("name", "Unknown"),
                "layer": block.get("layer", "0"),
                "insert_point": block.get("insert_point", {}),
                "properties": {"labels": [], "spec_value": None}
            }
            
            # 텍스트 병합 및 스펙 파싱 (예: "30A" 같은 텍스트가 있으면 spec_value로 분리)
            if block_id in mapping_dict:
                mapped_text_ids = mapping_dict[block_id]
                for text_entity in texts:
                    if (text_entity.get("handle") or text_entity.get("id")) in mapped_text_ids:
                        text_val = text_entity.get("text", "").strip()
                        entity["properties"]["labels"].append(text_val)
                        
                        # 간단한 파싱 예시: A, V, kW 등으로 끝나면 spec_value에 저장
                        if text_val.endswith(("A", "V", "kW", "W")):
                            entity["properties"]["spec_value"] = text_val
                            
            merged_entities.append(entity)
            
        return merged_entities