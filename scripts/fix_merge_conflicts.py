# One-off: remove git conflict markers and merge branches. Run from repo root:
#   py scripts/fix_merge_conflicts.py
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

AGENT_API_BLOCK = r'''# 도메인 코드 → 한글 매핑 (DOMAIN_MISMATCH 메시지용)
_DOMAIN_KR = {"arch": "건축", "elec": "전기", "fire": "소방", "pipe": "배관"}


async def _send_progress(session_id: str, step: str, message: str):
    """UI에 실시간 진행 메시지 브로드캐스트"""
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
'''


def replace_agent_api(text: str) -> str:
    if "<<<<<<< Updated upstream" not in text and "async def _send_progress" in text and "async def run_agent_background_task" in text:
        # broken merge without markers: two def headers glued
        bad = (
            "async def run_agent_background_task(session_id: str, domain: str, payload: dict, job_id: str, cad_cache_id: str = None, skip_classification: bool = False):\n"
            "async def _send_progress(session_id: str, step: str, message: str):"
        )
        if bad in text:
            text = text.replace(
                bad,
                "async def _send_progress(session_id: str, step: str, message: str):",
                1,
            )
            text = text.replace(
                "async def run_agent_background_task(session_id: str, domain: str, payload: dict, job_id: str, cad_cache_id: str | None = None):",
                "async def run_agent_background_task(\n"
                "    session_id: str,\n"
                "    domain: str,\n"
                "    payload: dict,\n"
                "    job_id: str,\n"
                "    cad_cache_id: str | None = None,\n"
                "    skip_classification: bool = False,\n"
                "):",
                1,
            )
            return text
    if "<<<<<<< Updated upstream" not in text:
        return text
    pat = re.compile(
        r"<<<<<<< Updated upstream\n"
        r"(# 도메인 코드 → 한글 매핑.*?\n"
        r"_DOMAIN_KR = \{.*?\n)\n"
        r"async def run_agent_background_task\(session_id: str, domain: str, payload: dict, job_id: str, cad_cache_id: str = None, skip_classification: bool = False\):\n"
        r"=======\n"
        r"(async def _send_progress.*?\n\n\n)"
        r"async def run_agent_background_task\(session_id: str, domain: str, payload: dict, job_id: str, cad_cache_id: str \| None = None\):\n"
        r">>>>>>> Stashed changes\n",
        re.DOTALL,
    )
    m = pat.search(text)
    if m:
        return pat.sub(AGENT_API_BLOCK, text, count=1)
    return text


def take_stashed(text: str) -> str:
    """Repeat until no conflict: keep Stashed (after =======)."""
    while "<<<<<<< Updated upstream" in text:
        m = re.search(
            r"<<<<<<< Updated upstream\n(.*?)=======\n(.*?)>>>>>>> Stashed changes\n",
            text,
            re.DOTALL,
        )
        if not m:
            break
        text = text[: m.start()] + m.group(2) + text[m.end() :]
    return text


def take_upstream(text: str) -> str:
    while "<<<<<<< Updated upstream" in text:
        m = re.search(
            r"<<<<<<< Updated upstream\n(.*?)=======\n(.*?)>>>>>>> Stashed changes\n",
            text,
            re.DOTALL,
        )
        if not m:
            break
        text = text[: m.start()] + m.group(1) + text[m.end() :]
    return text


def main() -> int:
    agent = ROOT / "backend/api/routers/agent_api.py"
    t = agent.read_text(encoding="utf-8")
    t2 = replace_agent_api(t)
    if t2 != t:
        agent.write_text(t2, encoding="utf-8")
        print("fixed", agent)
    else:
        print("no change or pattern mismatch", agent)

    for rel in [
        "frontend/src/api/agentApi.ts",
        "frontend/src/store/agentStore.ts",
        "frontend/src/hooks/useSocket.ts",
        "frontend/src/components/setting/ApiKeyManagerModal.tsx",
        "frontend/src/App.tsx",
    ]:
        p = ROOT / rel
        if not p.exists():
            print("skip missing", p)
            continue
        t = p.read_text(encoding="utf-8")
        if "<<<<<<<" not in t:
            print("ok (no markers)", rel)
            continue
        if rel == "frontend/src/api/agentApi.ts":
            t2 = take_stashed(t)  # VITE base URL
        elif rel == "frontend/src/store/agentStore.ts":
            # merge by hand: run dedicated merge
            t2 = merge_agent_store(t)
        elif rel == "frontend/src/hooks/useSocket.ts":
            t2 = merge_use_socket(t)
        elif rel == "frontend/src/components/setting/ApiKeyManagerModal.tsx":
            t2 = take_stashed(t)
        elif rel == "frontend/src/App.tsx":
            t2 = take_stashed(t)
        else:
            t2 = take_stashed(t)
        p.write_text(t2, encoding="utf-8")
        print("fixed", rel)
    return 0


def merge_agent_store(t: str) -> str:
    if "<<<<<<<" not in t:
        return t
    t = t.replace("<<<<<<< Updated upstream\n", "")
    t = t.replace("=======\n/** 'full' = 도면 전체 추출, 'focus' = 선택 객체 부분 추출 */\nexport type ExtractionMode = 'full' | 'focus';\n>>>>>>> Stashed changes\n", "")
    t = t.replace(">>>>>>> Stashed changes\n", "")
    t = t.replace("=======\n  /** 'full': 전체 도면 검토, 'focus': 선택 객체 부분 검토 */\n  extractionMode: ExtractionMode;\n  /** CAD_DATA_READY / CAD_ANALYZE_COMPLETE — unmappedLayers는 배관 매핑 미해결 레이어 목록 */\n  cadEvent: { sessionId: string; ts: number; unmappedLayers?: string[] } | null;\n", "")
    t = t.replace("<<<<<<< Updated upstream\n  cadEvent: { sessionId: string; ts: number } | null;\n  domainMismatch: DomainMismatchInfo | null;\n", "  domainMismatch: DomainMismatchInfo | null;\n  /** 'full': 전체 도면 검토, 'focus': 선택 객체 부분 검토 */\n  extractionMode: ExtractionMode;\n  /** CAD_DATA_READY / CAD_ANALYZE_COMPLETE — unmappedLayers는 배관 매핑 미해결 레이어 목록 */\n  cadEvent: { sessionId: string; ts: number; unmappedLayers?: string[] } | null;\n")
    t = t.replace("<<<<<<< Updated upstream\n  setCadSessionId: (id: string) => void;\n  setDomainMismatch: (info: DomainMismatchInfo) => void;\n  clearDomainMismatch: () => void;\n", "  setDomainMismatch: (info: DomainMismatchInfo) => void;\n  clearDomainMismatch: () => void;\n  setCadSessionId: (id: string, unmappedLayers?: string[]) => void;\n")
    t = t.replace("=======\n  setCadSessionId: (id: string, unmappedLayers?: string[]) => void;\n  clearCadUnmapped: () => void;\n>>>>>>> Stashed changes\n", "  clearCadUnmapped: () => void;\n")
    t = t.replace("<<<<<<< Updated upstream\n  setCadSessionId: (id) => set({ cadEvent: { sessionId: id, ts: Date.now() } }),\n  setDomainMismatch: (info) => set({ domainMismatch: info, isAnalyzing: false }),\n  clearDomainMismatch: () => set({ domainMismatch: null }),\n  clearResults: () =>\n    set({ reviewResults: [], isAnalyzing: false, activeObjectIds: [], domainMismatch: null }),\n=======\n", "  setDomainMismatch: (info) => set({ domainMismatch: info, isAnalyzing: false }),\n  clearDomainMismatch: () => set({ domainMismatch: null }),\n")
    t = t.replace(">>>>>>> Stashed changes\n", "")
    t = t.replace("=======\n", "")
    t = t.replace("<<<<<<< Updated upstream\n", "")
    t = t.replace(">>>>>>> Stashed changes\n", "")
    return t


def merge_use_socket(t: str) -> str:
    if "<<<<<<<" not in t:
        return t
    return take_stashed(t)


if __name__ == "__main__":
    sys.exit(main())
