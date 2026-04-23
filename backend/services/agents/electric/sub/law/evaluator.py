"""해석된 규칙 vs 매핑된 엔티티 기하 검사. (필요 시 Python/LLM 혼합)"""

from __future__ import annotations

import logging
from typing import Any, List

logger = logging.getLogger(__name__)


class EvaluatorAgent:
    def check(self, mapped_entities: Any, interpreted_rules: Any) -> List[dict]:
        _ = (mapped_entities, interpreted_rules)
        return []
