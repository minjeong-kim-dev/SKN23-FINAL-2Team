"""
File    : backend/services/agents/pipe/sub/mapping.py
Author  : 송주엽
Create  : 2026-04-09
Description : 배관(pipe) 도메인 CAD 매핑 에이전트.
              공통 BaseMappingAgent(common/mapping.py)를 상속하며
              DOMAIN="pipe" 로 DB를 조회한다.
              layer_role 지원 헬퍼(get_layer_role_map, compute_unmapped_layer_names)는
              arch_pipe_layer_split.py, agent_api.py, cad_interop.py에서 사용한다.

Modification History :
    - 2026-04-09 (송주엽) : 초기 작성
    - 2026-04-24 (송주엽) : common/mapping.py 기반으로 리팩토링 (479줄 → 박피)
"""

from typing import Any

from backend.services.agents.common.mapping import (
    BaseMappingAgent,
    _RuleEntry,               # re-export — 외부 참조 호환
    _is_ignored_layer,        # re-export — arch_pipe_layer_split:23, pipe_review_node:920
    _is_valid_uuid_str,
    _fetch_rules_cached,
    invalidate_mapping_cache,  # re-export — cad_interop:43
    get_mapping_cache_stats,
)

__all__ = [
    "MappingAgent",
    "_is_ignored_layer",
    "_RuleEntry",
    "get_layer_role_map",
    "compute_unmapped_layer_names",
    "invalidate_mapping_cache",
    "get_mapping_cache_stats",
]


class MappingAgent(BaseMappingAgent):
    """
    배관 도메인 매핑 에이전트 (DOMAIN="pipe").
    layer_role(arch/mep/aux) 컬럼을 DB에서 함께 로드한다.
    """
    DOMAIN = "pipe"


# ─── 배관 전용 헬퍼 ───────────────────────────────────────────────────────────

def get_layer_role_map(org_id: str | None) -> dict[str, str]:
    """
    DB에 명시된 레이어명 → 역할("arch"/"mep"/"aux") 맵을 반환한다.
    arch_pipe_layer_split.py, agent_api.py가 휴리스틱 분류보다 우선하여 사용한다.
    캐시된 _fetch_rules_cached 결과를 재사용하므로 추가 DB 쿼리 없음.
    """
    oid = (org_id or "").strip()
    if not (oid and _is_valid_uuid_str(oid)):
        return {}
    rules = _fetch_rules_cached("pipe", oid)
    role_map: dict[str, str] = {}
    for rule in rules:
        role = (rule.layer_role or "").strip().lower()
        if role in {"arch", "mep", "aux"} and rule.source_key:
            role_map[rule.source_key] = role
    return role_map


def compute_unmapped_layer_names(
    drawing_data: dict[str, Any],
    org_id: str | None,
) -> list[str]:
    """정규화된 도면 JSON에서 미매핑 레이어·블록명 목록을 반환한다. (순서 유지, 중복 제거)"""
    oid = (org_id or "").strip()
    mapper = MappingAgent(org_id=oid if _is_valid_uuid_str(oid) else None)
    mr = mapper.execute(drawing_data)
    raw = mr.get("unmapped") or []
    if not isinstance(raw, list):
        return []
    seen: set[str] = set()
    out: list[str] = []
    for x in raw:
        s = str(x).strip() if x is not None else ""
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out
