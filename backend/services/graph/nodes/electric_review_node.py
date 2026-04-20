"""
File    : backend/services/graph/nodes/electric_review_node.py
Author  : 김지우
Create  : 2026-04-17
Description : 전기 도메인 워크플로우 각 노드 및 sLLM 추론 로직 실행 함수

Modification History :
    - 2026-04-17 (김지우) : 초기 구조 생성
    - 2026-04-19 (김지우) : sLLM 전환 지원 및 RevisionAgent 연동을 위한 노드 구조 최적화
"""

from typing import Any, Dict
import json
import logging

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import ValidationError

from backend.core.config import settings
from backend.services.graph.state import AgentState, ReviewResult
from backend.services.agents.common.tools.electric_tools import ELECTRIC_TOOLS

from backend.services.agents.electric.sub.mapping import MappingAgent
from backend.services.agents.electric.sub.search import SearchAgent
from backend.services.agents.electric.sub.law import LawAgent
from backend.services.agents.electric.sub.modification import ModificationAgent
from backend.services.agents.electric.sub.drawing import DrawingAgent

logger = logging.getLogger(__name__)

# ==========================================
# 1. LLM 및 시스템 프롬프트 초기화
# ==========================================
# USE_SLLM 환경변수 기반 로컬(OpenAI)/런팟(vLLM) 통신 전환
use_sllm = getattr(settings, "USE_SLLM", False)
model_name = settings.LLM_MODEL_NAME if use_sllm else "gpt-4o-mini"
api_val = settings.LLM_API_KEY if use_sllm else settings.OPENAI_API_KEY
base_url_val = settings.LLM_ENDPOINT_URL if use_sllm else None

tool_enabled_llm = (
    ChatOpenAI(
        model=model_name,
        temperature=0,
        api_key=api_val,
        base_url=base_url_val,
    )
    .bind_tools(ELECTRIC_TOOLS)
    .with_retry(stop_after_attempt=3)
)

structured_llm = (
    ChatOpenAI(
        model=model_name,
        temperature=0,
        api_key=api_val,
        base_url=base_url_val,
    )
    .with_structured_output(ReviewResult)
    .with_retry(stop_after_attempt=3)
)

SYSTEM_PROMPT = """
너는 전기 도면 법규 검토 전문가다.
도면의 전력망 토폴로지와 부하 데이터를 기반으로 KEC 규정과 사용자 시방서를 검토한다.
필요 시 도구를 호출하여 전압강하, 이격거리, 허용전류를 계산하라.
"""

def build_context_prompt(state: AgentState) -> str:
    drawing_data = json.dumps(state.get("drawing_data", {}), ensure_ascii=False)
    
    # ✨ 추가: 앞서 RAG에서 찾아온 시방서 데이터를 텍스트로 합쳐서 프롬프트에 주입
    retrieved_specs = state.get("retrieved_specs", [])
    spec_text = "\n".join([f"- {spec.get('content')}" for spec in retrieved_specs]) if retrieved_specs else "적용된 시방서 없음 (기본 법규만 적용)"
    
    return f"[사용자 요청]\n{state.get('user_request', '')}\n\n[시방서 및 규정]\n{spec_text}\n\n[도면 데이터]\n{drawing_data}"

# ==========================================
# 2. 서브 에이전트 인스턴스화
# ==========================================
mapping_agent = MappingAgent()
search_agent = SearchAgent(db=None)
# ✨ 수정: llm_client 인자 제거 (시그니처 불일치 해결)
law_agent = LawAgent()    
mod_agent = ModificationAgent(llm_client=None)
drawing_agent = DrawingAgent()


# ==========================================
# 3. LangGraph 노드 함수들
# ==========================================
async def mapping_node(state: AgentState) -> Dict[str, Any]:
    """도면 데이터 매핑 및 토폴로지 분석"""
    raw_data = state.get("raw_drawing_data", {})
    logger.info("Executing Mapping Node...")
    
    result = await mapping_agent.execute(raw_data)
    
    return {
        "drawing_data": {
            "topology": result.get("topology", {}),
            "equipments": result.get("raw_mapped_state", {}),
            "load_analysis": result.get("load_analysis", {})
        }
    }

async def agent_node(state: AgentState) -> Dict[str, Any]:
    """도구를 활용한 주 추론 노드"""
    context_prompt = build_context_prompt(state)
    response = await tool_enabled_llm.ainvoke(
        [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=f"{context_prompt}\n\n필요한 툴을 호출하거나 검토를 마무리하라."),
            *state.get("messages", []),
        ]
    )
    return {"messages": [response], "current_step": "cross_checked"}

async def finalize_node(state: AgentState) -> Dict[str, Any]:
    """최종 결과를 ReviewResult 형식으로 정형화하는 노드"""
    context_prompt = build_context_prompt(state)
    try:
        result = await structured_llm.ainvoke(
            [
                SystemMessage(content=SYSTEM_PROMPT + "\n최종 검토 결과를 ReviewResult 형식으로 반환하라."),
                HumanMessage(content=context_prompt),
                *state.get("messages", []),
            ]
        )
        result_dict = result.model_dump() if hasattr(result, "model_dump") else dict(result)
        return {"review_result": result_dict, "current_step": "review_completed"}
    except ValidationError as exc:
        next_retry = state.get("retry_count", 0) + 1
        if next_retry >= 3:
            return {"current_step": "error", "retry_count": next_retry}
        return {
            "messages": [HumanMessage(content=f"형식 오류: {str(exc)} 다시 생성하라.")],
            "current_step": "finalize_retry",
            "retry_count": next_retry,
        }

async def modification_node(state: AgentState) -> Dict[str, Any]:
    """위반 사항을 분석하여 PendingFix 규격으로 대안 생성"""
    review_result = state.get("review_result", {})
    
    pending_fixes = []
    for idx, violation in enumerate(review_result.get("violations", [])):
        fix_calc = {"action": "MOVE", "new_coordinates": {}}
        
        pending_fixes.append({
            "fix_id": f"ELEC-FIX-{idx}",
            "equipment_id": violation.get("object_id", ""),
            "violation_type": violation.get("violation_type", ""),
            "action": fix_calc.get("action", "MOVE"),
            "description": violation.get("suggestion", ""),
            "proposed_fix": fix_calc.get("new_coordinates", {}),
            "handle": violation.get("object_id", "") 
        })
        
    return {"pending_fixes": pending_fixes, "current_step": "pending_fix_review"}

async def search_node(state: AgentState) -> Dict[str, Any]:
    """관련된 KEC 규정 검색 (현재 그래프에는 미연결, 확장용)"""
    equipments = state.get("drawing_data", {}).get("equipments", {})
    eq_types = list(set([eq.get("name") for eq in equipments.values()]))
    query = f"전기설비규정 KEC 이격거리 및 허용전류: {' '.join(eq_types)}"
    
    search_results = await search_agent.execute(query)
    spec_context = "\n".join([r.get("content", "") for r in search_results]) if search_results else "관련 규정 없음"
    return {"spec_context": spec_context}

async def law_check_node(state: AgentState) -> Dict[str, Any]:
    """수집된 법규와 툴을 활용한 정합성 검토 (현재 그래프에는 미연결, 확장용)"""
    equipments = state.get("drawing_data", {}).get("equipments", {})
    spec_context = state.get("spec_context", "")
    all_violations = []

    for target_id, eq_data in equipments.items():
        layout_str = json.dumps(eq_data, ensure_ascii=False)
        violations = await law_agent.check_compliance(target_id, spec_context, layout_str)
        if violations:
            all_violations.extend(violations)

    return {"violations": all_violations}

async def drawing_node(state: AgentState) -> Dict[str, Any]:
    """최종 C# 제어용 JSON 명령 생성"""
    fixes = state.get("pending_fixes", [])
    if not fixes:
        return {"drawing_commands": json.dumps({"actions": []})}
        
    commands_json = drawing_agent.generate_command(fixes)
    return {"drawing_commands": commands_json}