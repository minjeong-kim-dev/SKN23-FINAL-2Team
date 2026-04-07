"""
File    : backend/agents/factory.py
Author  : 김지우
Create  : 2026-04-07
Description : 도메인별(전기, 소방 등) 특화된 서브 에이전트를 생성하는 팩토리 클래스

Modification History :
    - 2026-04-07 (김지우) : 도메인 확장성을 고려한 에이전트 팩토리 구조 초기 설계
"""

class AgentFactory:
    @staticmethod
    def get_agent(domain: str):
        if domain == "electric":
            return ElectricMainAgent(
                search_index="idx_electric_spec", # 전기 시방서 벡터 인덱스
                law_context="KEC_2026",           # 전기 설비 규정
                mapping_logic="power_topology"    # 전력망 논리
            )
        elif domain == "fire":
            return FirefightingMainAgent(
                search_index="idx_fire_safety",   # 소방 안전 기준 인덱스
                law_context="NFPC_2026",          # 화재 안전 기준
                mapping_logic="coverage_radius"   # 소화 반경 논리
            )
        else:
            raise ValueError(f"지원하지 않는 도메인입니다: {domain}")

class DomainAgentBase:
    def __init__(self, search_index, law_context, mapping_logic):
        self.search_index = search_index
        self.law_context = law_context
        self.mapping_logic = mapping_logic

class ElectricMainAgent(DomainAgentBase):
    def run(self):
        # 전기 도메인 특화 추론 로직
        pass

class FirefightingMainAgent(DomainAgentBase):
    def run(self):
        # 소방 도메인 특화 추론 로직
        pass