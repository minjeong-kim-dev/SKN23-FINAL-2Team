"""
File    : backend/services/agents/fire/sub/review/compliance.py
Author  : 김민정
Create  : 2026-04-15
Description : 정제된 도면 데이터와 NFSC 기준을 비교하여 위반 사항을 진단합니다.

Modification History:
    - 2026-04-15 (김민정) : NFSC 기반 법규 준수 여부 진단 로직 구현 
    - 2026-04-18 (김지우) : llm_service 연동으로 리팩터링
"""

import asyncio
import json
import logging
from backend.services.llm_service import generate_answer  # ✨ 통합 LLM 서비스 임포트
from backend.core.config import settings

_MAX_SPEC_CONTEXT_CHARS = 40_000
_MAX_LAYOUT_DATA_CHARS = 200_000
_MAX_LAYOUT_PER_CHUNK_CHARS = 50_000
_MAX_COMPLIANCE_LLM_CONCURRENT = 4

def _dedupe_violations(violations: list) -> list:
    best: dict[tuple, dict] = {}
    for v in violations or []:
        if not isinstance(v, dict): continue
        key = (
            str(v.get("equipment_id") or ""),
            str(v.get("violation_type") or ""),
        )
        existing = best.get(key)
        if existing is None or len(str(v.get("reason") or "")) > len(str(existing.get("reason") or "")):
            best[key] = v
    return list(best.values())

def _split_elements_by_json_size(elements: list) -> list[list]:
    if not elements: return []
    chunks: list[list] = []
    i, n = 0, len(elements)
    while i < n:
        best: list = [elements[i]]
        for size in range(1, n - i + 1):
            part = elements[i : i + size]
            s = json.dumps({"elements": part}, ensure_ascii=False)
            if len(s) <= _MAX_LAYOUT_PER_CHUNK_CHARS:
                best = part
            else:
                break
        chunks.append(best)
        i += len(best)
    return chunks

class ComplianceAgent:
    def __init__(self, llm_client=None):
        pass # 더 이상 주입된 클라이언트 사용 안함

    async def check_rules(self, parsed_data: dict, nfsc_context: str) -> dict:
        """
        정제된 도면 데이터와 수집된 NFSC 법규 문맥을 비교하여 위반 리스트를 생성합니다.
        """
        elements = (parsed_data or {}).get("elements", [])
        if not elements and not parsed_data.get("parsed_entities"):
            # fallback for legacy format
            elements = parsed_data.get("parsed_entities", [])
            
        layout_str = json.dumps(parsed_data, ensure_ascii=False)
        spec_n = len(nfsc_context or "")
        lay_n = len(layout_str)

        if lay_n <= _MAX_LAYOUT_DATA_CHARS and spec_n <= _MAX_SPEC_CONTEXT_CHARS and (lay_n + spec_n) < 250_000:
            return await self._check_chunk(layout_str, nfsc_context)

        parts = _split_elements_by_json_size(elements)
        total = len(parts)
        if not parts:
            return {"violations": []}

        sem = asyncio.Semaphore(_MAX_COMPLIANCE_LLM_CONCURRENT)

        async def _one(k: int, el_chunk: list) -> list:
            async with sem:
                sub: dict = {"elements": el_chunk}
                sub_str = json.dumps(sub, ensure_ascii=False)
                info = f"\n(검토 구간: {k + 1}/{total} 청크)"
                res = await self._check_chunk(sub_str, nfsc_context, extra_user_suffix=info)
                return res.get("violations", [])

        chunk_results = await asyncio.gather(*(_one(k, parts[k]) for k in range(total)), return_exceptions=True)
        merged: list = []
        for r in chunk_results:
            if isinstance(r, list):
                merged.extend(r)
        
        return {"violations": _dedupe_violations(merged)}

    async def _check_chunk(self, layout_str: str, nfsc_context: str, extra_user_suffix: str = "") -> dict:
        system_prompt = """
        당신은 NFSC(국가화재안전기준) 위반 진단 전문가입니다.
        제공된 [NFSC 기준]에 따라 [파싱된 도면 데이터]의 객체들을 검토하고 위반 사항을 리스트업하십시오.

        [출력 스키마]
        {
          "violations": 
          [
            {
              "equipment_id": "설비 ID",
              "violation_type": "유형 (예: SPACING_ERROR, RADIUS_ERROR)",
              "reference_rule": "근거 법규 문구",
              "current_value": "현재 측정값",
              "required_value": "기준값",
              "reason": "위반 사유 설명",
              "severity": "CRITICAL / WARNING",
              "x": 0.0,
              "y": 0.0
            }
          ]
        }"""

        user_prompt = f"""
        [NFSC 기준]:
        {nfsc_context[:_MAX_SPEC_CONTEXT_CHARS]}

        [파싱된 도면 데이터]:
        {layout_str[:_MAX_LAYOUT_DATA_CHARS]}
        
        위 데이터를 분석하여 위반 사항을 JSON으로 출력하십시오.
        {extra_user_suffix}
        """

        try:
            # ✨ llm_service 사용
            result = await generate_answer(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                response_format={"type": "json_object"}
            )
            if isinstance(result, str):
                try:
                    result = json.loads(result)
                except Exception:
                    result = {"violations": []}
            return result
            
        except Exception as e:
            logging.error(f"[ComplianceAgent] 법규 진단 중 오류 발생: {str(e)}")
            return {"violations": []}