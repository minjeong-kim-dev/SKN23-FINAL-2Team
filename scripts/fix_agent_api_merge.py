# -*- coding: utf-8 -*-
from pathlib import Path
import re

p = Path(__file__).resolve().parents[1] / "backend/api/routers/agent_api.py"
t = p.read_text(encoding="utf-8")

MERGED = """# 도메인 코드 → 한글 매핑 (DOMAIN_MISMATCH 메시지용)
_DOMAIN_KR = {"arch": "건축", "elec": "전기", "fire": "소방", "pipe": "배관"}


async def _send_progress(session_id: str, step: str, message: str):
    \"\"\"UI에 실시간 진행 메시지 브로드캐스트\"\"\"
    await manager.send_to_group(
        {"action": "AGENT_PROGRESS", "session_id": session_id, "step": step, "message": message},
        "ui",
    )


async def run_agent_background_task(
    session_id: str,
    domain: str,
    payload: dict,
    job_id: str,
    cad_cache_id: str | None = None,
    skip_classification: bool = False,
):
"""

if "<<<<<<< Updated upstream" in t:
    t = re.sub(
        r"<<<+ Updated upstream\n.*?=======\n"
        r"async def _send_progress\(session_id: str, step: str, message: str\):"
        r".*?async def run_agent_background_task\([^)]+:\)\n"
        r">>>>>+ Stashed changes\n",
        MERGED,
        t,
        count=1,
        flags=re.DOTALL,
    )
    p.write_text(t, encoding="utf-8")
    print("resolved conflict markers + merged")
else:
    bad = (
        "async def run_agent_background_task(session_id: str, domain: str, payload: dict, job_id: str, cad_cache_id: str = None, skip_classification: bool = False):\n"
        "async def _send_progress"
    )
    if bad in t:
        t = t.replace(
            bad,
            "async def _send_progress",
            1,
        )
        t = t.replace(
            "async def run_agent_background_task(session_id: str, domain: str, payload: dict, job_id: str, cad_cache_id: str | None = None):",
            MERGED.rstrip() + "\n",
            1,
        )
        p.write_text(t, encoding="utf-8")
        print("fixed glued defs without markers")
    else:
        print("no change needed")
