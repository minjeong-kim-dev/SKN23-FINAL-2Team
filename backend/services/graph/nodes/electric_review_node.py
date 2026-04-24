"""
File    : backend/services/graph/nodes/electric_review_node.py
Author  : 김지우
Create  : 2026-04-17
Description : 전기 도메인 워크플로우 각 노드 및 sLLM 추론 로직 실행 함수

Modification History :
    - 2026-04-17 (김지우) : 초기 구조 생성
    - 2026-04-19 (김지우) : sLLM 전환 지원 및 RevisionAgent 연동을 위한 노드 구조 최적화
    - 2026-04-20 (김지우) : ElectricAgentState(Pydantic) 기반 결정론적 전기 도메인 노드 모음
              - 팀의 공통 state.py를 배제하고, 독자적인 S3/Redis 상태 관리와 좌/우뇌 분리 모델을 적용합니다.
              - ElectricAgentState(Pydantic) 기반 결정론적 전기 도메인 노드 모음
              - RAG 시스템(Search + Reranker) 통합 및 org_id 기반 테넌트 격리 적용
"""

import json
import logging
from typing import Any, Dict

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from backend.core.config import settings
from backend.services.agents.electric.schemas import ElectricAgentState, WorkflowPhase
from backend.services.agents.electric.state_manager import RedisStateManager
from backend.services.agents.electric.audit_logger import SystemAuditLogger

from backend.services.agents.electric.sub.mapping import MappingAgent
from backend.services.agents.electric.sub.topology import TopologyBuilder
from backend.services.agents.electric.sub.law.interpreter import InterpreterAgent
from backend.services.agents.electric.sub.law.evaluator import EvaluatorAgent
from backend.services.agents.electric.sub.drawing import DrawingAgent

from backend.services.agents.electric.sub.retrieval.search import SearchAgent
from backend.services.agents.electric.sub.retrieval.reranker import RerankerAgent
from backend.services.agents.electric.sub.modification.planner import PlannerAgent
from backend.services.agents.electric.sub.modification.solver import SolverAgent
from backend.services.payload_service import should_preserve_full_entities

logger = logging.getLogger(__name__)

state_manager = RedisStateManager()
audit_logger = SystemAuditLogger()

mapping_agent = MappingAgent()
topology_builder = TopologyBuilder()
search_agent = SearchAgent(db=None)
reranker_agent = RerankerAgent()
interpreter_agent = InterpreterAgent()
evaluator_agent = EvaluatorAgent()
planner_agent = PlannerAgent()
drawing_agent = DrawingAgent()

use_sllm = getattr(settings, "USE_SLLM", False)
model_name = settings.LLM_MODEL_NAME if use_sllm else settings.OPENAI_MODEL_NAME
api_val = settings.LLM_API_KEY if use_sllm else settings.OPENAI_API_KEY
base_url_val = settings.LLM_ENDPOINT_URL if use_sllm else None

llm = ChatOpenAI(
    model=model_name,
    temperature=0,
    api_key=api_val,
    base_url=base_url_val,
)

async def query_node(state: ElectricAgentState) -> Dict[str, Any]:
    """감사 결과 및 도면 상태를 기반으로 사용자의 자유 질의에 답변하는 노드"""
    logger.info(f"[{state.session_id}] Node: QUERY")
    
    context = f"""
    [발견된 위반 사항]: {state.violations}
    [제안된 수정안]: {state.proposed_fixes}
    [참조된 법규 요약]: {[d.get('content')[:200] for d in state.retrieved_docs]}
    """
    
    system_prompt = f"""너는 KEC 및 현장 시방서를 기반으로 전기 도면 감사 결과를 설명하는 전문 가이드다. 
아래 컨텍스트를 바탕으로 사용자의 질문에 답변하라.
[Context]
{context}"""
    
    history_messages = []
    for chat in state.chat_history:
        if chat.get("role") == "user":
            history_messages.append(HumanMessage(content=chat.get("content", "")))
        elif chat.get("role") == "assistant":
            history_messages.append(SystemMessage(content=chat.get("content", "")))

    response = await llm.ainvoke([
        SystemMessage(content=system_prompt),
        *history_messages,
        HumanMessage(content=state.user_query)
    ])
    
    return {"ai_response": response.content}

# ==========================================
# 2. LangGraph 노드 함수들
# ==========================================

def _filter_entities_by_selection(drawing_data: dict, active_ids: list[str]) -> dict:
    """active_object_ids가 있으면 해당 엔티티만 남기고, 없으면 전체 반환"""
    if not active_ids:
        return drawing_data
    id_set = set(active_ids)
    entities = drawing_data.get("entities") or drawing_data.get("elements") or []
    filtered = [e for e in entities if e.get("handle") in id_set or e.get("id") in id_set]
    if not filtered:
        return drawing_data
    return {**drawing_data, "entities": filtered}


async def mapping_node(state: ElectricAgentState) -> Dict[str, Any]:
    """[Phase 1] 좌뇌: 물리적 매핑 및 전력 계통도 구축"""
    from backend.services.cad_service import cad_service

    raw_data = await cad_service.get_drawing_data(state.session_id)
    if not raw_data:
        logger.error(f"[{state.session_id}] 도면 데이터 없음 — Redis/S3 캐시 확인 필요")
        return {"current_phase": WorkflowPhase.MAPPED, "mapped_entities": []}

    if state.active_object_ids and not should_preserve_full_entities(raw_data):
        raw_data = _filter_entities_by_selection(raw_data, state.active_object_ids)

    logger.info(f"[{state.session_id}] Node: MAPPING — entities={len(raw_data.get('entities', []))}")

    # 1. 매핑 및 토폴로지 분석
    mapping_result = await mapping_agent.execute(raw_data)
    equipments_dict = mapping_result.get("equipments", {})
    
    lines = raw_data.get("lines", []) + raw_data.get("polylines", [])
    topology_result = topology_builder.execute(equipments_dict, lines)
    
    final_mapped_data = {
        "equipments": equipments_dict,
        "topology_tree": topology_result.get("topology_tree", {}),
        "load_analysis": topology_result.get("load_analysis", {})
    }
    
    # 2. Redis 상태 저장
    await state_manager.transition_state(
        state.session_id, WorkflowPhase.MAPPED, mapped_entities=[final_mapped_data]
    )
    return {"current_phase": WorkflowPhase.MAPPED, "mapped_entities": [final_mapped_data]}

async def retrieval_node(state: ElectricAgentState) -> Dict[str, Any]:
    """[Phase 2] 좌뇌: 하이브리드 검색 및 리랭킹 (보안 및 최적화)"""
    logger.info(f"[{state.session_id}] Node: RETRIEVAL")
    
    # 1. 검색 쿼리 생성 (매핑된 설비 기반)
    equipments = state.mapped_entities[0].get("equipments", {}) if state.mapped_entities else {}
    eq_names = list(set([eq.get("name") for eq in equipments.values()]))
    query = f"전기설비규정 KEC 이격거리 허용전류: {' '.join(eq_names)}"
    
    # 2. Search: org_id를 사용하여 테넌트 격리 검색
    raw_docs = await search_agent.execute(query, org_id=state.org_id, limit=10)
    
    # 3. Rerank: 도면 데이터와 관련 없는 규정 제거 및 압축
    refined_docs = await reranker_agent.execute(
        retrieved_docs=raw_docs, 
        mapped_entities=state.mapped_entities,
        top_k=3
    )
    
    await state_manager.transition_state(
        state.session_id, WorkflowPhase.RETRIEVED, retrieved_docs=refined_docs
    )
    return {"current_phase": WorkflowPhase.RETRIEVED, "retrieved_docs": refined_docs}

async def interpretation_node(state: ElectricAgentState) -> Dict[str, Any]:
    """[Phase 3] 우뇌: 검색된 텍스트를 수치 규칙으로 변환"""
    logger.info(f"[{state.session_id}] Node: INTERPRETATION")
    
    spec_context = "\n".join([d.get("content", "") for d in state.retrieved_docs])
    
    # 1. InterpreterAgent를 통한 수치 추출
    interpreted_rules = await interpreter_agent.analyze(spec_context)
    
    # 2. 추출된 규칙을 State에 저장 (transition_state 활용)
    await state_manager.transition_state(
        state.session_id, WorkflowPhase.INTERPRETED, interpreted_rules=interpreted_rules
    )
    return {"current_phase": WorkflowPhase.INTERPRETED, "interpreted_rules": interpreted_rules}

async def evaluation_node(state: ElectricAgentState) -> Dict[str, Any]:
    """[Phase 4] 좌뇌: 해석된 규칙과 도면 좌표 정밀 비교 (Python)"""
    logger.info(f"[{state.session_id}] Node: EVALUATION")
    
    # 1. EvaluatorAgent(Python) 실행
    violations = evaluator_agent.check(
        mapped_entities=state.mapped_entities, 
        interpreted_rules=getattr(state, 'interpreted_rules', [])
    )
    
    await state_manager.transition_state(
        state.session_id, WorkflowPhase.EVALUATED, violations=violations
    )
    
    # 감사 로그 기록
    for v in violations:
        audit_logger.record_violation(state, v.get("object_id"), v.get("violation_type"), v.get("reason"))
        
    return {"current_phase": WorkflowPhase.EVALUATED, "violations": violations}

async def planning_node(state: ElectricAgentState) -> Dict[str, Any]:
    """[Phase 5] 우뇌: 위반 해결을 위한 전략 수립"""
    logger.info(f"[{state.session_id}] Node: PLANNING")
    
    # 1. PlannerAgent(LLM) 실행
    plans = await planner_agent.plan(state.violations, state.mapped_entities)
    
    await state_manager.transition_state(
        state.session_id, WorkflowPhase.PLANNED, proposed_fixes=plans
    )
    return {"current_phase": WorkflowPhase.PLANNED, "proposed_fixes": plans}

async def approval_node(state: ElectricAgentState) -> Dict[str, Any]:
    """[Phase 6] HITL: 사용자 승인 대기 및 S3 KMS 백업"""
    # 상태 전이 시 RedisStateManager가 S3 KMS 업로드를 자동 수행함
    await state_manager.transition_state(state.session_id, WorkflowPhase.PENDING_APPROVAL)
    return {"current_phase": WorkflowPhase.PENDING_APPROVAL}

async def solver_drawing_node(state: ElectricAgentState) -> Dict[str, Any]:
    """[Phase 7] 좌뇌: 최종 좌표 계산 및 CAD 명령 생성"""
    # 1. DrawingAgent 명령 생성
    commands = drawing_agent.generate_command(state.proposed_fixes)
    
    await state_manager.transition_state(state.session_id, WorkflowPhase.COMPLETED)
    return {"current_phase": WorkflowPhase.COMPLETED}