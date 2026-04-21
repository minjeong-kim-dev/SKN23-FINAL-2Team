"""
File    : backend/api/deps/license_auth.py
Description : licenses.api_key → org_id 해석. X-API-Key 또는 Authorization: Bearer
"""

from __future__ import annotations

from fastapi import Depends, Header, HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.database import get_db


async def get_authenticated_org_id(
    db: AsyncSession = Depends(get_db),
    x_api_key: str | None = Header(None, alias="X-API-Key"),
    authorization: str | None = Header(None),
) -> str:
    api_key = (x_api_key or "").strip()
    if not api_key and authorization:
        auth = authorization.strip()
        if auth.lower().startswith("bearer "):
            api_key = auth[7:].strip()
    if not api_key:
        raise HTTPException(status_code=401, detail="API Key가 필요합니다.")

    result = await db.execute(
        text(
            "SELECT CAST(l.org_id AS text) AS org_id FROM licenses l "
            "WHERE l.api_key = :key AND l.status = 'active' LIMIT 1"
        ),
        {"key": api_key},
    )
    row = result.mappings().first()
    if not row:
        raise HTTPException(status_code=401, detail="유효하지 않은 API Key입니다.")
    return str(row["org_id"])


def require_same_org(requested_org_id: str, authenticated_org_id: str) -> None:
    if requested_org_id != authenticated_org_id:
        raise HTTPException(
            status_code=403,
            detail="org_id가 라이선스 조직과 일치하지 않습니다.",
        )
