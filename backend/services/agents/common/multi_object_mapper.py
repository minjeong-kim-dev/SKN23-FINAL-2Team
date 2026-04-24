"""
File    : backend/services/agents/common/multi_object_mapper.py
Author  : 송주엽
Create  : 2026-04-16
Description : 도면 내 다중 CAD 객체 간 최적 매핑을 결정하는 공통 유틸리티.
              배관·건축·전기·소방 등 모든 도메인 에이전트에서 재사용 가능합니다.

              ── 주요 함수 ─────────────────────────────────────────────────
              calculate_mapping_score()   — 가중치 기반 휴리스틱 점수 계산
              find_best_match()           — 후보 목록에서 최적 객체 선택
              llm_fallback_resolver()     — 점수가 모호할 때 sLLM 최종 판단
              ────────────────────────────────────────────────────────────

              ── 사용법 ──────────────────────────────────────────────────
              from backend.services.agents.common.multi_object_mapper import (
                  calculate_mapping_score,
                  find_best_match,
                  llm_fallback_resolver,
              )

              # 1. 점수 계산 (레이어 보너스는 도메인별로 다르게 설정)
              score = calculate_mapping_score(
                  text_entity, block_entity,
                  layer_bonus_config={"block_layer": "L4", "text_layer": "TEX", "bonus": 20.0},
              )

              # 2. 최적 매핑 자동 선택
              best, is_ambiguous, second = find_best_match(text_entity, candidates)

              # 3. 모호할 때 LLM 판단
              if is_ambiguous:
                  winner_handle = await llm_fallback_resolver(
                      text_entity, best, second, domain_hint="배관"
                  )
              ────────────────────────────────────────────────────────────

Modification History :
    - 2026-04-16 (송주엽) : 공통 다중객체 매핑 모듈 최초 작성
                            calculate_mapping_score / find_best_match /
                            llm_fallback_resolver 구현
    - 2026-04-19 (김지우) : OpenAI API 사용으로 수정
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

@dataclass
class LayerBonusConfig:
    """
    도메인별 레이어 보너스 설정.
    """
    block_layer: str = ""
    text_layer: str = ""
    bonus: float = 20.0

def _get_pos(entity: dict[str, Any]) -> tuple[float, float] | None:
    """엔티티의 위치 좌표를 추출합니다."""
    pos = entity.get("insert_point") or entity.get("position") or entity.get("center") or {}
    try:
        return float(pos.get("x", 0)), float(pos.get("y", 0))
    except (TypeError, ValueError):
        return None


def _bbox_overlap(a: dict, b: dict) -> bool:
    """두 엔티티의 bbox가 겹치거나 근접한지 확인합니다."""
    a_bbox = a.get("bbox") or {}
    b_bbox = b.get("bbox") or {}
    if not a_bbox or not b_bbox:
        return False
    try:
        margin = 50.0
        return not (
            float(a_bbox.get("max_x", 0)) + margin < float(b_bbox.get("min_x", 0)) or
            float(b_bbox.get("max_x", 0)) + margin < float(a_bbox.get("min_x", 0)) or
            float(a_bbox.get("max_y", 0)) + margin < float(b_bbox.get("min_y", 0)) or
            float(b_bbox.get("max_y", 0)) + margin < float(a_bbox.get("min_y", 0))
        )
    except (TypeError, ValueError):
        return False


def calculate_mapping_score(
    text_entity: dict[str, Any],
    block_entity: dict[str, Any],
    *,
    max_distance_mm: float = 2000.0,
    distance_weight: float = 0.05,
    layer_bonus_config: LayerBonusConfig | None = None,
) -> float:
    score = 0.0

    t_pos = _get_pos(text_entity)
    b_pos = _get_pos(block_entity)

    dist = float("inf")
    if t_pos and b_pos:
        dist = math.hypot(t_pos[0] - b_pos[0], t_pos[1] - b_pos[1])

        if dist < 100:
            score += 500.0
        elif dist < 500:
            score += 300.0
        elif dist < max_distance_mm:
            score += max(0.0, (max_distance_mm - dist) * distance_weight)

    if _bbox_overlap(text_entity, block_entity):
        score += 200.0

    try:
        t_rot = float(text_entity.get("rotation", 0))
        b_rot = float(block_entity.get("rotation", 0))
        angle_diff = abs(t_rot - b_rot) % 180

        if angle_diff < 5 or angle_diff > 175:
            score += 50.0
        elif 85 < angle_diff < 95:
            score -= 30.0
    except (TypeError, ValueError):
        pass

    if layer_bonus_config:
        b_layer = str(block_entity.get("layer", ""))
        t_layer = str(text_entity.get("layer", ""))
        if (
            layer_bonus_config.block_layer and b_layer == layer_bonus_config.block_layer
            and layer_bonus_config.text_layer and t_layer == layer_bonus_config.text_layer
        ):
            score += layer_bonus_config.bonus

    return score

@dataclass
class MappingResult:
    best: dict[str, Any] | None        = None
    best_score: float                  = 0.0
    second: dict[str, Any] | None      = None
    second_score: float                = 0.0
    is_ambiguous: bool                 = False
    all_scores: list[tuple[dict, float]] = field(default_factory=list)

def find_best_match(
    text_entity: dict[str, Any],
    candidates: list[dict[str, Any]],
    *,
    ambiguity_threshold: float = 10.0,
    score_kwargs: dict | None = None,
) -> MappingResult:
    if not candidates:
        return MappingResult()

    kwargs = score_kwargs or {}
    scored: list[tuple[dict, float]] = [
        (cand, calculate_mapping_score(text_entity, cand, **kwargs))
        for cand in candidates
    ]
    scored.sort(key=lambda x: x[1], reverse=True)

    best_entity, best_score = scored[0]
    result = MappingResult(
        best=best_entity,
        best_score=best_score,
        all_scores=scored,
    )

    if len(scored) >= 2:
        second_entity, second_score = scored[1]
        result.second = second_entity
        result.second_score = second_score
        result.is_ambiguous = (best_score - second_score) <= ambiguity_threshold

    return result

async def llm_fallback_resolver(
    text_entity: dict[str, Any],
    candidate_a: dict[str, Any],
    candidate_b: dict[str, Any],
    domain_hint: str = "",
) -> str:
    """
    두 후보 간 점수 차이가 작아 자동 판단이 어려울 때 OpenAI를 통해 최종 결정을 위임합니다.
    """
    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_openai import ChatOpenAI

    from backend.core.config import settings

    domain_str = f" ({domain_hint} 도메인)" if domain_hint else ""
    handle_a = str(candidate_a.get("handle", "A"))
    handle_b = str(candidate_b.get("handle", "B"))

    system_prompt = (
        f"너는 CAD 도면 분석{domain_str} 전문가다.\n"
        "주어진 텍스트 엔티티가 어느 블록 엔티티와 연결되는지 판단한다.\n"
        "반드시 두 handle 중 하나만 출력하라. 설명 없이 handle 값만 출력하라."
    )

    user_prompt = (
        f"[텍스트 엔티티]\n{json.dumps(text_entity, ensure_ascii=False, indent=2)}\n\n"
        f"[후보 A — handle: {handle_a}]\n{json.dumps(candidate_a, ensure_ascii=False, indent=2)}\n\n"
        f"[후보 B — handle: {handle_b}]\n{json.dumps(candidate_b, ensure_ascii=False, indent=2)}\n\n"
        f"이 텍스트와 올바르게 연결되는 엔티티의 handle 을 하나만 출력하라.\n"
        f"선택지: {handle_a} 또는 {handle_b}"
    )

    try:
        # OpenAI 환경으로 수정
        llm = ChatOpenAI(
            model=settings.OPENAI_MODEL_NAME,
            temperature=0,
            api_key=settings.OPENAI_API_KEY,
        )
        response = await llm.ainvoke(
            [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
        )
        answer = response.content.strip()

        if handle_b in answer and handle_a not in answer:
            return handle_b
        return handle_a

    except Exception as exc:  # noqa: BLE001
        logger.error("[llm_fallback_resolver] LLM 호출 실패, 후보 A 반환: %s", exc)
        return handle_a

async def auto_map_entities(
    text_entities: list[dict[str, Any]],
    block_entities: list[dict[str, Any]],
    *,
    ambiguity_threshold: float = 10.0,
    domain_hint: str = "",
    score_kwargs: dict | None = None,
    llm_concurrency: int = 8,
) -> list[dict[str, Any]]:
    import asyncio

    auto_results: list[dict[str, Any]] = []
    ambiguous_tasks: list[tuple[dict, dict, dict]] = []

    for text_ent in text_entities:
        mapping_result = find_best_match(
            text_ent,
            block_entities,
            ambiguity_threshold=ambiguity_threshold,
            score_kwargs=score_kwargs,
        )

        if mapping_result.best is None:
            continue

        if mapping_result.is_ambiguous and mapping_result.second is not None:
            ambiguous_tasks.append((text_ent, mapping_result.best, mapping_result.second))
        else:
            auto_results.append({
                "text_handle":  str(text_ent.get("handle", "")),
                "block_handle": str(mapping_result.best.get("handle", "")),
                "score":        mapping_result.best_score,
                "method":       "auto",
            })

    llm_results: list[dict[str, Any]] = []
    if ambiguous_tasks:
        sem = asyncio.Semaphore(llm_concurrency)

        async def _resolve(t: dict, a: dict, b: dict) -> dict | None:
            async with sem:
                try:
                    winner = await llm_fallback_resolver(t, a, b, domain_hint=domain_hint)
                    score = (
                        find_best_match(t, [a, b], score_kwargs=score_kwargs).best_score
                    )
                    return {
                        "text_handle":  str(t.get("handle", "")),
                        "block_handle": winner,
                        "score":        score,
                        "method":       "llm_fallback",
                    }
                except Exception as exc:
                    logger.error("[auto_map_entities] LLM fallback 실패: %s", exc)
                    return None

        resolved = await asyncio.gather(
            *(_resolve(t, a, b) for t, a, b in ambiguous_tasks)
        )
        llm_results = [r for r in resolved if r is not None]

    return auto_results + llm_results