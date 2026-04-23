"""위반 목록 → 수정 전략/제안(프로posed_fixes). (필요 시 LLM)"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


class PlannerAgent:
    async def plan(
        self, violations: Any, mapped_entities: Any
    ) -> List[Dict[str, Any]]:
        _ = (mapped_entities, violations)
        return []
