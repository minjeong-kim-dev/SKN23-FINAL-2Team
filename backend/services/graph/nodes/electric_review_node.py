"""
File    : services/graph/nodes/electric_review_node.py
Author  : 김지우
Create  : 2026-04-17
Description : 전기 도메인 워크플로우 각 노드(Mapping, Search, Law, Modification, Drawing) 실행 함수
"""

from typing import Any, Dict
import json
import logging

from backend.services.agents.electric.sub.mapping import MappingAgent
from backend.services.agents.electric.sub.search import SearchAgent
from backend.services.agents.electric.sub.law import LawAgent
from backend.services.agents.electric.sub.modification import ModificationAgent
from backend.services.agents.electric.sub.drawing import DrawingAgent

from backend.services.graph.state import AgentState

logger = logging.getLogger(__name__)

# 각 서브 에이전트 인스턴스화 (실제 운영 시 DI 컨테이너나 Config에서 주입)
mapping_agent = MappingAgent()
search_agent = SearchAgent(db_conn=None) # DB 커넥션 래핑 필요
law_agent = LawAgent(llm_client=None)    # LLM 클라이언트 래핑 필요
mod_agent = ModificationAgent(llm_client=None)
drawing_agent = DrawingAgent()

async def mapping_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """1. 도면 데이터 매핑 및 토폴로지 분석"""
    raw_data = state.get("raw_drawing_data", {})
    logger.info("Executing Mapping Node...")
    
    result = await mapping_agent.execute(raw_data)
    
    return {
        "topology": result.get("topology", {}),
        "equipments": result.get("raw_mapped_state", {}),
        "load_analysis": result.get("load_analysis", {})
    }

async def search_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """2. 관련된 KEC 규정 검색"""
    equipments = state.get("equipments", {})
    # 예: 도면에 있는 기기 종류를 취합하여 관련된 법규만 검색 (최적화)
    eq_types = list(set([eq.get("name") for eq in equipments.values()]))
    query = f"전기설비규정 KEC 이격거리 및 허용전류: {' '.join(eq_types)}"
    
    # search_agent.execute 로직이 동기/비동기인지에 따라 await 적용
    search_results = search_agent.execute(query)
    spec_context = "\n".join([row[0] for row in search_results]) if search_results else "관련 규정 없음"
    
    return {"spec_context": spec_context}

async def law_check_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """3. 수집된 법규와 툴을 활용한 정합성 검토"""
    equipments = state.get("equipments", {})
    spec_context = state.get("spec_context", "")
    all_violations = []

    # 전체 장비에 대해 순회하며 검증 (배치 처리로 최적화 가능)
    for target_id, eq_data in equipments.items():
        layout_str = json.dumps(eq_data, ensure_ascii=False)
        # law_agent 내부에서 @tool(ELECTRIC_TOOLS)을 바인딩하여 호출하도록 설계됨
        violations = law_agent.check_compliance(target_id, spec_context, layout_str)
        if violations:
            all_violations.extend(violations)

    return {"violations": all_violations}

async def modification_node(state: AgentState) -> AgentState:
    """위반 사항을 분석하여 PendingFix 규격으로 대안 생성"""
    review_result = state.get("review_result", {})
    equipments = state.get("drawing_data", {}).get("equipments", {}) # mapping_node에서 저장한 장비 데이터
    
    pending_fixes = []
    
    # ReviewResult 내의 violations 리스트 순회
    for idx, violation in enumerate(review_result.get("violations", [])):
        # ModificationAgent 내부 로직을 통해 좌표/제어 계산
        fix_calc = mod_agent._calculate_new_position(...) # 기존 로직 재활용
        
        # state.py의 PendingFix 규격에 완벽히 맞춤
        pending_fixes.append({
            "fix_id": f"ELEC-FIX-{idx}",
            "equipment_id": violation.get("object_id", ""),
            "violation_type": violation.get("violation_type", ""),
            "action": fix_calc.get("action", "MOVE"),
            "description": violation.get("suggestion", ""),
            "proposed_fix": fix_calc.get("new_coordinates", {}),
            "handle": violation.get("object_id", "") # C# 제어용
        })
        
    return {"pending_fixes": pending_fixes, "current_step": "pending_fix_review"}

async def drawing_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """5. 최종 C# 제어용 JSON 명령 생성"""
    fixes = state.get("proposed_fixes", [])
    
    # 수정 사항이 없으면 빈 명령 반환
    if not fixes:
        return {"drawing_commands": json.dumps({"actions": []})}
        
    commands_json = drawing_agent.generate_command(fixes)
    return {"drawing_commands": commands_json}