"""검색된 시방/규정 텍스트를 수치 규칙으로 변환. (필요 시 LLM 보강)"""

from __future__ import annotations

import logging
from typing import Any, List

logger = logging.getLogger(__name__)


class InterpreterAgent:
    async def analyze(self, spec_context: str) -> List[Any]:
        if not (spec_context or "").strip():
            return []
        # 스텁: 구조화된 규칙은 향후 LLM/규칙엔진으로 대체
        return []
