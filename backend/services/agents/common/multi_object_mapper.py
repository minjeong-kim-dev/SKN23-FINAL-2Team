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
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


# =========================================================
# 1. 레이어 보너스 설정 (도메인별로 교체해서 사용)
# =========================================================
@dataclass
class LayerBonusConfig:
    """
    도메인별 레이어 보너스 설정.

    - block_layer : 블록(심볼) 엔티티가 속해야 할 레이어명
    - text_layer  : 텍스트 엔티티가 속해야 할 레이어명
    - bonus       : 조건 충족 시 가산할 점수

    예시:
        배관 도메인 — LayerBonusConfig(block_layer="L4", text_layer="TEX", bonus=20.0)
        건축 도메인 — LayerBonusConfig(block_layer="A-WALL", text_layer="A-ANNO", bonus=15.0)
    """
    block_layer: str = ""
    text_layer: str = ""
    bonus: float = 20.0


# =========================================================
# 2. 매핑 점수 계산 (가중치 휴리스틱)
# =========================================================
def calculate_mapping_score(
    text_entity: dict[str, Any],
    block_entity: dict[str, Any],
    *,
    max_distance_mm: float = 2000.0,
    distance_weight: float = 0.05,
    layer_bonus_config: LayerBonusConfig | None = None,
) -> float:
    """
    텍스트 엔티티와 블록(심볼) 엔티티 사이의 매핑 적합도 점수를 계산합니다.

    Args:
        text_entity        : 텍스트 엔티티 dict
                             필수 키: "insert_point" {"x": float, "y": float},
                                     "rotation" (float, 도 단위)
                             선택 키: "layer" (str)
        block_entity       : 블록 엔티티 dict (동일 구조)
        max_distance_mm    : 거리 점수를 적용할 최대 거리 (기본 2,000 mm)
        distance_weight    : mm 당 거리 점수 가중치 (기본 0.05)
        layer_bonus_config : 레이어 일치 시 부여할 보너스 설정.
                             None 이면 레이어 보너스 없음.

    Returns:
        float — 점수가 높을수록 매핑 적합도가 높습니다.

    점수 구성:
        1. 거리 점수  : max_distance_mm 이내에서 가까울수록 가산
        2. 회전각 점수: 두 엔티티의 rotation 이 평행(0°/180°)에 가까울수록 +100,
                        수직(90°)에 가까울수록 -50
        3. 레이어 점수: layer_bonus_config 설정값과 일치하면 bonus 가산
    """
    score = 0.0

    # ── 1. 거리 점수 ─────────────────────────────────────────────────────────
    t_pos = text_entity.get("insert_point") or text_entity.get("position") or {}
    b_pos = block_entity.get("insert_point") or block_entity.get("position") or {}

    try:
        dist = math.hypot(
            float(t_pos.get("x", 0)) - float(b_pos.get("x", 0)),
            float(t_pos.get("y", 0)) - float(b_pos.get("y", 0)),
        )
        score += max(0.0, (max_distance_mm - dist) * distance_weight)
    except (TypeError, ValueError):
        pass  # 좌표 없음 → 거리 점수 0

    # ── 2. 회전각 일치도 점수 (핵심) ─────────────────────────────────────────
    try:
        t_rot = float(text_entity.get("rotation", 0))
        b_rot = float(block_entity.get("rotation", 0))
        angle_diff = abs(t_rot - b_rot) % 180

        if angle_diff < 5 or angle_diff > 175:       # 거의 평행 → 최고점
            score += 100.0
        elif 85 < angle_diff < 95:                   # 수직 → 최악
            score -= 50.0
        # 그 외 중간값 → 점수 변화 없음
    except (TypeError, ValueError):
        pass

    # ── 3. 레이어 보너스 ─────────────────────────────────────────────────────
    if layer_bonus_config:
        b_layer = str(block_entity.get("layer", ""))
        t_layer = str(text_entity.get("layer", ""))
        if (
            layer_bonus_config.block_layer and b_layer == layer_bonus_config.block_layer
            and layer_bonus_config.text_layer and t_layer == layer_bonus_config.text_layer
        ):
            score += layer_bonus_config.bonus

    return score


# =========================================================
# 3. 최적 매핑 선택
# =========================================================
@dataclass
class MappingResult:
    """find_best_match 의 반환값."""
    best: dict[str, Any] | None        = None   # 최고 점수 후보
    best_score: float                  = 0.0
    second: dict[str, Any] | None      = None   # 2위 후보 (모호성 판단용)
    second_score: float                = 0.0
    is_ambiguous: bool                 = False  # True → LLM fallback 권장
    all_scores: list[tuple[dict, float]] = field(default_factory=list)


def find_best_match(
    text_entity: dict[str, Any],
    candidates: list[dict[str, Any]],
    *,
    ambiguity_threshold: float = 10.0,
    score_kwargs: dict | None = None,
) -> MappingResult:
    """
    텍스트 엔티티에 가장 잘 맞는 블록 엔티티를 후보 목록에서 선택합니다.

    Args:
        text_entity           : 매핑 대상 텍스트 엔티티
        candidates            : 후보 블록 엔티티 목록
        ambiguity_threshold   : 1·2위 점수 차이가 이 값 이하이면 is_ambiguous=True
        score_kwargs          : calculate_mapping_score 에 전달할 추가 인수
                                (max_distance_mm, distance_weight, layer_bonus_config 등)

    Returns:
        MappingResult

    사용 예:
        result = find_best_match(
            text_entity,
            block_candidates,
            ambiguity_threshold=10.0,
            score_kwargs={"layer_bonus_config": LayerBonusConfig("L4", "TEX", 20.0)},
        )
        if result.is_ambiguous:
            winner = await llm_fallback_resolver(
                text_entity, result.best, result.second, domain_hint="배관"
            )
    """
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


# =========================================================
# 4. LLM Fallback — 모호한 경우 sLLM 이 최종 판단
# =========================================================
async def llm_fallback_resolver(
    text_entity: dict[str, Any],
    candidate_a: dict[str, Any],
    candidate_b: dict[str, Any],
    domain_hint: str = "",
) -> str:
    """
    두 후보 간 점수 차이가 작아 자동 판단이 어려울 때 sLLM 에게 최종 결정을 위임합니다.

    Args:
        text_entity  : 텍스트 엔티티 (handle, text, position, rotation, layer 포함)
        candidate_a  : 후보 A 엔티티 (handle, type, position, layer 등 포함)
        candidate_b  : 후보 B 엔티티
        domain_hint  : 도메인 설명 (예: "배관", "건축") — 프롬프트 품질 향상용

    Returns:
        str — 선택된 후보의 handle 값.
              LLM 호출 실패 시 candidate_a 의 handle 을 반환합니다.

    내부 동작:
        1. 두 후보를 JSON 으로 직렬화해 프롬프트에 포함
        2. sLLM 에게 "어느 쪽 handle 이 텍스트와 연결되는가?" 만 답하도록 요청
        3. 응답에서 handle 값을 파싱해 반환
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
        llm = ChatOpenAI(
            model="qwen3.5-27b-qlora",
            temperature=0,
            base_url=settings.VLLM_SERVER_URL,
            api_key=settings.VLLM_API_KEY,
        )
        response = await llm.ainvoke(
            [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
        )
        answer = response.content.strip()

        # handle_a / handle_b 중 하나가 포함돼 있으면 해당 handle 반환
        if handle_b in answer and handle_a not in answer:
            return handle_b
        return handle_a  # 기본: A (파싱 실패 시도 포함)

    except Exception as exc:  # noqa: BLE001
        logger.error("[llm_fallback_resolver] LLM 호출 실패, 후보 A 반환: %s", exc)
        return handle_a


# =========================================================
# 5. 편의 함수: 엔티티 목록 전체에 대해 매핑 수행
# =========================================================
async def auto_map_entities(
    text_entities: list[dict[str, Any]],
    block_entities: list[dict[str, Any]],
    *,
    ambiguity_threshold: float = 10.0,
    domain_hint: str = "",
    score_kwargs: dict | None = None,
) -> list[dict[str, Any]]:
    """
    텍스트 엔티티 목록과 블록 엔티티 목록을 자동으로 1:1 매핑합니다.

    - 점수가 명확한 경우: 자동으로 최고 점수 후보와 매핑
    - 점수가 모호한 경우: llm_fallback_resolver 를 호출해 LLM 판단

    Args:
        text_entities       : 매핑할 텍스트 엔티티 목록
        block_entities      : 블록(심볼) 엔티티 후보 목록
        ambiguity_threshold : 1·2위 점수 차이 임계값 (이하이면 LLM fallback)
        domain_hint         : LLM fallback 프롬프트에 전달할 도메인 설명
        score_kwargs        : calculate_mapping_score 추가 인수

    Returns:
        매핑 결과 목록 [
            {
                "text_handle"  : str,
                "block_handle" : str,
                "score"        : float,
                "method"       : "auto" | "llm_fallback",
            },
            ...
        ]
    """
    results: list[dict[str, Any]] = []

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
            winner_handle = await llm_fallback_resolver(
                text_ent,
                mapping_result.best,
                mapping_result.second,
                domain_hint=domain_hint,
            )
            method = "llm_fallback"
            score = (
                mapping_result.best_score
                if winner_handle == str(mapping_result.best.get("handle", ""))
                else mapping_result.second_score
            )
        else:
            winner_handle = str(mapping_result.best.get("handle", ""))
            method = "auto"
            score = mapping_result.best_score

        results.append({
            "text_handle":  str(text_ent.get("handle", "")),
            "block_handle": winner_handle,
            "score":        score,
            "method":       method,
        })

    return results
