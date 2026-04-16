"""
File    : services/agents/electric/electric_tools.py
Author  : 김지우
Create  : 2026-04-17
Description : 전기 도메인 특화 수치 연산 및 규정 검증 도구 모음 (LangChain @tool)
"""

import math
from langchain_core.tools import tool
import json
import asyncio
from backend.services.vector_service import (
    hybrid_search_permanent_chunks_with_rerank,
    hybrid_search_temp_chunks_with_rerank
)
from backend.core.database import get_db as get_db_session

@tool
def calculate_voltage_drop_tool(length_m: float, current_a: float, area_sqmm: float, phase: str = "1") -> str:
    """
    단상 또는 3상 회로의 전압 강하(e)를 계산합니다. (KEC 규격 기반 표식)
    
    Args:
        length_m: 전선 길이 (m)
        current_a: 부하 전류 (A)
        area_sqmm: 전선 단면적 (SQ, mm^2)
        phase: 상 방식 ("1": 단상 2선식, "3": 3상 3선식/4선식)
        
    Returns:
        계산된 전압강하값(V)과 판단 결과 문자열
    """
    try:
        # 단상 2선식 공식: e = (35.6 * L * I) / (1000 * A)
        # 3상 3선/4선식 공식: e = (30.8 * L * I) / (1000 * A)
        coef = 35.6 if phase == "1" else 30.8
        voltage_drop = (coef * float(length_m) * float(current_a)) / (1000 * float(area_sqmm))
        
        return f"전압강하 계산 결과: {voltage_drop:.2f}V (공식 계수: {coef} 적용)"
    except Exception as e:
        return f"계산 오류: {str(e)}"

@tool
def check_clearance_distance_tool(x1: float, y1: float, x2: float, y2: float, required_mm: float) -> str:
    """
    도면 상 두 객체 간의 2D 이격 거리를 계산하고 규정(required_mm) 위반 여부를 판별합니다.
    
    Args:
        x1, y1: 대상 객체 1의 좌표
        x2, y2: 대상 객체 2의 좌표
        required_mm: 법적 최소 이격 거리 (mm)
        
    Returns:
        실제 거리 및 위반 여부 (PASS/FAIL)
    """
    actual_dist = math.hypot(x1 - x2, y1 - y2)
    status = "PASS" if actual_dist >= required_mm else "FAIL"
    
    return f"실측 이격거리: {actual_dist:.1f}mm / 기준: {required_mm}mm -> 판정: [{status}]"

@tool
def calculate_cable_ampacity_tool(load_watt: float, voltage: float = 220.0, power_factor: float = 0.9) -> str:
    """
    설비 부하 용량(W)을 바탕으로 회로의 예상 전류(A)를 산출하여 허용 전류 검토를 돕습니다.
    
    Args:
        load_watt: 총 부하 용량 (W)
        voltage: 기준 전압 (V, 기본 220V)
        power_factor: 역률 (기본 0.9)
        
    Returns:
        산출된 부하 전류 (A)
    """
    try:
        # I = P / (V * cosθ)
        current = load_watt / (voltage * power_factor)
        return f"산출된 회로 전류: {current:.2f}A (역률 {power_factor} 적용)"
    except ZeroDivisionError:
        return "계산 오류: 전압이나 역률이 0입니다."

"""
File    : backend/services/agents/electric/electric_tools.py
Description : 임시 및 영구 시방서를 통합 검색하는 전기 특화 도구

Modification History :
    - 2026-04-17 (김지우) : 국가 표준 + 임시 시방서 통합 검색(Dual-Search) 로직 반영
"""


@tool
async def search_electric_law_tool(query: str, spec_guid: str = None, org_id: str = None) -> str:
    """
    KEC 국가 표준과 프로젝트별 임시 시방서를 통합 검색합니다.
    spec_guid와 org_id가 제공되면 임시 시방서를 우선적으로 검토합니다.
    """
    async for db in get_db_session():
        try:
            # 1. 비동기 병렬 검색 (임시와 영구를 동시에 검색하여 속도 최적화)
            tasks = [
                hybrid_search_permanent_chunks_with_rerank(
                    db=db, query=query, domain="elec", final_limit=3
                )
            ]
            
            # 프로젝트 전용 임시 시방서 정보가 있다면 추가 검색
            if spec_guid and org_id:
                tasks.append(
                    hybrid_search_temp_chunks_with_rerank(
                        db=db, query=query, spec_guid=spec_guid, org_id=org_id, final_limit=3
                    )
                )

            search_results = await asyncio.gather(*tasks)
            
            permanent_results = search_results[0]
            temp_results = search_results[1] if len(search_results) > 1 else []

            # 2. 컨텍스트 구성 (구분을 명확히 하여 LLM에게 전달)
            combined_context = []
            
            if temp_results:
                combined_context.append("=== [필독] 프로젝트 전용 임시 시방서 조항 (우선순위 높음) ===")
                for chunk in temp_results:
                    combined_context.append(f"[임시지침] {chunk.content}")
            
            if permanent_results:
                combined_context.append("\n=== 국가 표준 전기설비규정 (KEC) 및 표준 시방서 ===")
                for chunk in permanent_results:
                    combined_context.append(f"[국가표준] {chunk.content}")

            if not combined_context:
                return "관련된 규정을 찾을 수 없습니다."

            return "\n".join(combined_context)
            
        except Exception as e:
            return f"통합 검색 중 오류 발생: {str(e)}"


ELECTRIC_TOOLS = [
    search_electric_law_tool,
    calculate_voltage_drop_tool,
    check_clearance_distance_tool,
    calculate_cable_ampacity_tool
]