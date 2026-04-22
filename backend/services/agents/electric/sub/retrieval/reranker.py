"""검색 문서를 도면 맥락에 맞게 재정렬/압축."""

from __future__ import annotations

import logging
from typing import Any, List, Optional

logger = logging.getLogger(__name__)


class RerankerAgent:
    async def execute(
        self,
        retrieved_docs: List[dict],
        mapped_entities: Any,
        top_k: int = 3,
    ) -> List[dict]:
        docs = retrieved_docs or []
        return docs[: max(0, int(top_k))]
