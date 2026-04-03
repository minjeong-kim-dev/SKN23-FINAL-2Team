# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**CAD-SLLM Agent System** — An AI-powered AutoCAD plugin that embeds a React web UI via WebView2, providing 6 specialized design review agents (electrical, piping, architecture, fire safety, QC, free query).

## Commands

### Frontend (React + Vite + TypeScript)

```bash
cd frontend
npm install
npm run dev       # Dev server at http://localhost:5173
npm run build     # Production build to frontend/dist/
npm run lint      # ESLint check
npm run preview   # Preview production build
```

### C# Plugin (CadSllmAgent)

Build with Visual Studio 2022+ or dotnet CLI:

```bash
cd CadSllmAgent
dotnet build      # Debug build targeting net10.0-windows
dotnet build -c Release
```

Debug profile: launches AutoCAD 2027 (`acad.exe`) with the compiled DLL as a plugin script.

## Architecture

Three-layer system with JSON-based IPC:

```
AutoCAD → C# Plugin (AgentPalette) → WebView2 → React UI → (Python backend, stub)
```

### C# Plugin (`CadSllmAgent/`)

- **`PluginEntry.cs`** — `IExtensionApplication` lifecycle; registers "AI Agent" ribbon tab with a single `STARTAGENT` button on AutoCAD startup (via `Application.Idle` to avoid race conditions)
- **`commands/AgentCommands.cs`** — `LOADRIBBON` command (manual ribbon reload) + 6 agent `[CommandMethod]` handlers (`AELEC`, `APIPE`, `AARCH`, `AFIRE`, `AQC`, `AFREE`) that call `AgentPalette.ShowPalette(agentName)`
- **`UI/AgentPalette.cs`** — Creates an AutoCAD `PaletteSet`, embeds `WebView2` (user data at `%TEMP%/CadSllmAgent_WebView2`), loads `http://localhost:5173/?agent={agentName}`, syncs AutoCAD color theme (`COLORTHEME` sysvar) to React on navigation
- **`Interop/WebViewMessageHandler.cs`** — Receives JSON from React, parses `action` + `payload`, handles `EXTRACT_DATA` and `USER_CHAT`

> **`plugin/`** — Legacy/alternative C# implementation (separate from the main `CadSllmAgent/` project, not built by the `.slnx`). Contains older versions of `UI/`, `commands/`, and `interop/`.

### Frontend (`frontend/src/`)

- **`main.tsx`** — React root mount
- **`App.tsx`** — Main UI: agent selector, chat panel, mock review workflow, dark theme
- **`components/chat/AgentChat.tsx`** — Chat interface component
- **`api/interop.ts`** — IPC bridge: `sendToCad(action, payload)` and `listenFromCad(callback)` via `window.chrome.webview`
- **`store/agentStore.ts`** — Zustand global state: messages, cadData, active agent (currently **not wired into `App.tsx`**; `App.tsx` uses local React state instead)

### IPC Message Protocol

All messages are JSON with `{ action: string, payload: any }`.

C# → React: `CHANGE_AGENT` (switches active agent + resets chat), `SET_THEME` (dark/light from `COLORTHEME`), `CAD_DATA_EXTRACTED`  
React → C#: `EXTRACT_DATA`, `USER_CHAT`, `START_REVIEW`

Frontend detects C# environment via `window.chrome.webview` existence.

### Backend (`backend/`)

FastAPI 서버. `backend/app.py`가 진입점이며 모든 라우터를 등록한다.

- **`core/config.py`** — `pydantic-settings` 기반 환경변수 (`.env` 로드)
- **`core/database.py`** — SQLAlchemy async 엔진 + pgvector 초기화 (`init_db`)
- **`api/routes/`** — 엔드포인트별 라우터 (auth, chat, documents, sessions, reports)
- **`api/schemas/`** — Pydantic 요청/응답 모델
- **`models/`** — ORM 모델 (`ReviewSession`, `Regulation` with pgvector `Vector` 컬럼)
- **`services/agent_service.py`** — agent_type 문자열을 받아 도메인 에이전트로 라우팅
- **`services/agents/`** — 도메인별 에이전트 (base_agent.py 상속); 각 담당자가 `_build_system_prompt()` 구현
- **`services/llm_service.py`** — OpenAI-compatible 클라이언트 (GPT-4o / Qwen3 vLLM 공용)
- **`services/rag_service.py`** — pgvector 유사도 검색 파이프라인

```bash
cd SKN23-FINAL-2TEAM
cp .env.example .env   # LLM_API_KEY 등 채우기
docker compose up -d   # DB + Langfuse 시작
cd backend
uv pip install -r requirements.txt
uvicorn backend.app:app --reload   # http://localhost:8000/docs
```

### MCP Server (`mcp_server/`)

에이전트가 호출하는 툴 서버 (FastAPI, port 8001). `tools/` 하위에 cad_tools, rag_tools, regulation_tools가 있다.

```bash
cd mcp_server
uv pip install -r requirements.txt
uvicorn mcp_server.server:app --port 8001 --reload
```

## Team → File Ownership

| 담당자 | 주요 파일/영역 |
|--------|--------------|
| 양창일 (PM) | `mcp_server/server.py`, `backend/core/`, `services/agents/free_agent.py`, `services/llm_service.py` (AI-01/02/03, INF-05/10) |
| 송주엽 | `docker-compose.yml`, `backend/models/`, `services/rag_service.py`, `mcp_server/tools/rag_tools.py`, `services/agents/pipe_agent.py` (INF-01~09, DB-01~06, AI-05) |
| 김지우 | `CadSllmAgent/` (C# 전체), `services/agents/elec_agent.py`, DOC-01~06 (CAD-01~04, AI-04) |
| 김다빈 | `services/agents/arch_agent.py`, `api/routes/reports.py`, RES-01~07 (AI-06, API-04) |
| 김민정 | `services/agents/fire_agent.py`, Langfuse 연동, `frontend/src/` React 웹 (AI-07, EVAL-01~06, WEB-01~03, REP-01~02) |

## Key Dependencies

- **C#**: `AutoCAD.NET` (AutoCAD API), `Microsoft.Web.WebView2` 1.0.3065.39, `.NET 10.0-windows`
- **Frontend**: React 19, Vite 8, TypeScript, Tailwind CSS 4 (dark mode via `darkMode: 'class'`), Zustand 5
- **Backend**: FastAPI, SQLAlchemy async, asyncpg, pgvector, openai SDK, langfuse
- **Infra**: Docker Compose (pgvector/pg16, Langfuse), RunPod vLLM (Qwen3 72B)

## Agent Types

| Command | Korean | Domain |
|---------|--------|--------|
| `AELEC` | 전기 | Electrical |
| `APIPE` | 배관 | Piping |
| `AARCH` | 건축 | Architecture |
| `AFIRE` | 소방 | Fire Safety |
| `AQC`   | 범용QC | General QC |
| `AFREE` | 자유질의 | Free Query |
