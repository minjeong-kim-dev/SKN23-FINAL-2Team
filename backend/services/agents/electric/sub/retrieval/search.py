"""하이브리드 검색 (org_id 테넌트 격리 — DB 연동은 추후)"""

from __future__ import annotations

import logging
from typing import Any, List, Optional

logger = logging.getLogger(__name__)


class SearchAgent:
    def __init__(self, db: Any = None) -> None:
        self.db = db

    async def execute(
        self, query: str, org_id: Optional[str] = None, limit: int = 10
    ) -> List[dict]:
        _ = (query, org_id, limit, self.db)
        return []
