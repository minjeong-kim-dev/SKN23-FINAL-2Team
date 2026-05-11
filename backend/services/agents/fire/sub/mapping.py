<<<<<<< Updated upstream
"""
File    : backend/services/agents/fire/sub/mapping.py
Author  : 김민정
Create  : 2026-04-15
Description : 소방(fire) 도메인 CAD 매핑 에이전트.
              공통 BaseMappingAgent(common/mapping.py)를 상속하며
              DOMAIN="fire" 로 DB를 조회한다.
              소방 전용 장비 접두어(스프링클러, 감지기, 소화전 등)를 추가 제공한다.

Modification History :
    - 2026-04-15 (김민정) : 초기 작성 (단순 dict 룩업)
    - 2026-04-24 (송주엽) : common/mapping.py 기반으로 전면 재작성
                            org_id 기반 DB 룰 로드 및 lru_cache 적용
"""

from backend.services.agents.common.mapping import (
    BaseMappingAgent,
    _is_ignored_layer,
    invalidate_mapping_cache,
    get_mapping_cache_stats,
)

__all__ = [
    "MappingAgent",
    "_is_ignored_layer",
    "invalidate_mapping_cache",
    "get_mapping_cache_stats",
]


class MappingAgent(BaseMappingAgent):
    """
    소방 도메인 매핑 에이전트 (DOMAIN="fire").
    소방 전용 장비 접두어를 추가로 제공한다.
    """
    DOMAIN = "fire"

    def _get_domain_prefix_map(self) -> dict[str, str]:
        return {
            "SPK":  "스프링클러헤드",
            "AF":   "자동화재감지기",
            "HYD":  "소화전",
            "FDH":  "화재감지기",
            "SMK":  "연기감지기",
            "HTD":  "열감지기",
            "MCP":  "수동조작함",
            "FP":   "소화펌프",
            "ALV":  "경보밸브",
            "FCV":  "유량제어밸브",
            "RFV":  "릴리프밸브",
            "DPRV": "건식예작동밸브",
            "PRV":  "감압밸브",
            "FLW":  "유수검지기",
            "TAM":  "탬퍼스위치",
            "FS":   "유수검지스위치",
            "PS":   "압력스위치",
            "FHC":  "소화호스릴함",
            "EX":   "소화기",
        }
=======
"""
File    : backend/services/agents/fire/sub/mapping.py
Author  : 김민정
Create  : 2026-04-15
Description : 소방 도면 엔티티를 전수 조사하여 도면의 기구 배치 구조를 파악합니다. (도면 매핑 중심)

Modification History :
    - 2026-04-15 (김민정) : 도면 전수조사(Scanning) 중심으로 개편 및 용어 매핑 로직 분리
"""
import json
import logging
from backend.services.agents.common.spatial_utils import analyze_proximity
from .query import QueryAgent

class MappingAgent:
    """
    도면 내의 모든 레이어와 블록명을 전수 조사하여 도면의 물리적 엔티티 목록을 구성하고,
    QueryAgent가 용어 해석을 할 수 있도록 유니크한 용어 리스트를 추출합니다.
    """
    def __init__(self):
        """
        도면 매핑 에이전트를 초기화합니다.
        """
        pass

    def execute(self, drawing_data: dict):
        """
        입력된 도면 데이터를 파싱하여 유니크한 레이어/블록 목록을 추출합니다.
        이 결과는 FireAgent에서 QueryAgent의 resolve_terms 호출 시 입력값으로 사용됩니다.
        """
        if isinstance(drawing_data, str):
            try:
                drawing_data = json.loads(drawing_data)
            except json.JSONDecodeError:
                logging.error("[MappingAgent] Invalid JSON format received.")
                return {
                    "entities": [],
                    "unique_terms": [],
                    "total_count": 0,
                    "status": "error"
                }

        entities = drawing_data.get("entities", [])
        
        # 1. 도면 내 유니크한 용어(레이어/블록명) 추출
        # 이 목록은 RAG를 통한 표준 타입 매핑의 핵심 데이터가 됩니다.
        unique_layers = set()
        unique_blocks = set()
        
        for entity in entities:
            layer = entity.get("layer")
            block = entity.get("block_name")
            if layer: 
                unique_layers.add(layer)
            if block: 
                unique_blocks.add(block)

        # 2. 용어 표준화 (DB 매핑 적용)
        rules = QueryAgent._fetch_fire_rules_cached()
        raw_terms = list(unique_layers | unique_blocks)
        standardized_terms = set()
        for term in raw_terms:
            standard_term = term
            for slang, standard in rules.items():
                if slang in standard_term:
                    standard_term = standard_term.replace(slang, standard)
            standardized_terms.add(standard_term)

        # 3. 구조화된 데이터 반환
        # FireAgent는 이 'unique_terms'를 활용해 지능형 매핑을 수행합니다.
        refined_entities = analyze_proximity(entities)
        return {
            "entities": refined_entities,
            "unique_terms": list(standardized_terms),
            "total_count": len(entities),
            "status": "scanned"
        }
>>>>>>> Stashed changes
