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
```

### Backend (FastAPI)

Run from the **repo root** (not from `backend/`):

```bash
cp .env.example .env          # fill in LLM_API_KEY etc.
docker compose up -d          # starts db + backend + mcp_server + langfuse
# OR for local dev without Docker:
cd backend && uv pip install -r requirements.txt
uvicorn backend.app:app --reload   # http://localhost:8000/docs
```

### MCP Server (FastMCP, port 8001)

```bash
cd mcp_server && uv pip install -r requirements.txt
python -m mcp_server.server          # stdio mode (MCP standard)
fastmcp dev mcp_server/server.py     # dev mode with MCP Inspector
```

### C# Plugin (CadSllmAgent)

```bash
cd CadSllmAgent
dotnet build              # Debug, targeting net10.0-windows
dotnet build -c Release
```

Debug profile launches AutoCAD 2027 (`acad.exe`) with the compiled DLL as plugin.

## Architecture

Four-layer system with JSON-based IPC:

```
AutoCAD ↔ C# Plugin (AgentPalette/WebView2) ↔ React UI ↔ FastAPI Backend ↔ LLM/pgvector
                                                                    ↕
                                                              MCP Server (FastMCP)
```

### C# Plugin (`CadSllmAgent/`)

- **`PluginEntry.cs`** — `IExtensionApplication` lifecycle; registers "AI Agent" ribbon tab via `Application.Idle` to avoid race conditions
- **`commands/AgentCommands.cs`** — `LOADRIBBON` + 6 `[CommandMethod]` handlers (`AELEC`, `APIPE`, `AARCH`, `AFIRE`, `AQC`, `AFREE`) → `AgentPalette.ShowPalette(agentName)`
- **`UI/AgentPalette.cs`** — `PaletteSet` + `WebView2` loading `http://localhost:5173/?agent={name}`; syncs AutoCAD `COLORTHEME` sysvar to React
- **`Interop/WebViewMessageHandler.cs`** — Handles JSON from React: `EXTRACT_DATA`, `USER_CHAT`

> **`plugin/`** — Legacy implementation, not built by `.slnx`. Ignore for new development.

### Frontend (`frontend/src/`)

- **`api/interop.ts`** — IPC bridge via `window.chrome.webview` (detected at runtime; mock-safe)
- **`store/agentStore.ts`** — Zustand store for messages/cadData/activeAgent — **currently not wired into `App.tsx`**; `App.tsx` uses local state instead
- Dark mode uses Tailwind `darkMode: 'class'`; theme is driven by `SET_THEME` message from C#

### IPC Message Protocol

All messages: `{ action: string, payload: any }`

| Direction | Actions |
|-----------|---------|
| C# → React | `CHANGE_AGENT`, `SET_THEME`, `CAD_DATA_EXTRACTED` |
| React → C# | `EXTRACT_DATA`, `USER_CHAT`, `START_REVIEW` |

### Backend (`backend/`)

- **`app.py`** — FastAPI entry; registers `ApiKeyMiddleware` (all `/api/v1/*`) + CORS; calls `init_db()` on startup
- **`core/config.py`** — `pydantic-settings`; loads `.env` from repo root. Key vars: `DATABASE_URL`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, `MCP_SERVER_URL`, `LANGFUSE_*`, `JWT_SECRET`
- **`core/middleware.py`** — `ApiKeyMiddleware` guards all API routes
- **`services/agent_service.py`** — Routes `agent_type` string (Korean: "전기", "배관" etc.) to domain agent class
- **`services/agents/base_agent.py`** — Abstract base: RAG search → system prompt → LLM call → post-process. Subclasses implement `_build_system_prompt()`; optionally override `_post_process()`
- **`services/llm_service.py`** — `AsyncOpenAI` client; appends CAD JSON to user message when `cad_data` provided. Temperature fixed at 0.1
- **`services/rag_service.py`** — pgvector similarity search pipeline
- **`services/graph/`** — LangGraph orchestration (**stub; not yet wired**):
  - `state.py` — `GraphState` TypedDict shared across all nodes
  - `orchestrator.py` — `run_graph()` currently calls nodes sequentially; LangGraph `StateGraph` is TODO
  - `nodes/entity_parser.py`, `nodes/annotation_gen.py` — graph nodes

### MCP Server (`mcp_server/`)

Uses **FastMCP** (not plain FastAPI). Runs in stdio mode per MCP standard protocol.

Registered tools: `extract_cad_data`, `search_regulation`, `lookup_regulation`, `free_query`

### Infrastructure (Docker Compose)

`docker compose up -d` starts all 4 services:

| Service | Port | Notes |
|---------|------|-------|
| `db` | 5432 | pgvector/pg16; volume `pgdata` |
| `backend` | 8000 | hot-reload via volume mount |
| `mcp_server` | 8001 | hot-reload via volume mount |
| `langfuse` | 3000 | monitoring dashboard |

## Key Known TODOs (in-progress stubs)

- `services/graph/orchestrator.py` — LangGraph `StateGraph` wiring + parallel `Send` API not yet implemented
- `agentStore.ts` — not wired into `App.tsx`
- `base_agent._post_process()` — JSON violation parsing not implemented
- MCP server — FastMCP install and AutoCAD plugin connection test pending

## Team → File Ownership

| 담당자 | 주요 파일/영역 |
|--------|--------------|
| 양창일 (PM) | `mcp_server/server.py`, `backend/core/`, `services/graph/`, `services/agents/free_agent.py`, `services/llm_service.py` |
| 송주엽 | `docker-compose.yml`, `backend/models/`, `services/rag_service.py`, `services/retriever.py`, `services/file_service.py`, `mcp_server/tools/rag_tools.py`, `services/agents/pipe_agent.py` |
| 김지우 | `CadSllmAgent/` (C# 전체), `services/agents/elec_agent.py` |
| 김다빈 | `services/agents/arch_agent.py`, `services/agents/qc_agent.py`, `api/routes/reports.py` |
| 김민정 | `services/agents/fire_agent.py`, Langfuse 연동, `frontend/src/` React 웹 |

## Key Dependencies

- **C#**: `AutoCAD.NET`, `Microsoft.Web.WebView2` 1.0.3065.39, `.NET 10.0-windows`
- **Frontend**: React 19, Vite 8, TypeScript, Tailwind CSS 4, Zustand 5
- **Backend**: FastAPI, SQLAlchemy async, asyncpg, pgvector, openai SDK, langgraph 0.2, langfuse, faiss-cpu, python-jose (JWT)
- **MCP**: fastmcp
- **Infra**: Docker Compose (pgvector/pg16, Langfuse), RunPod vLLM (Qwen3 72B)

## Agent Types

| Command | agent_type (Korean) | Domain |
|---------|---------------------|--------|
| `AELEC` | 전기 | Electrical |
| `APIPE` | 배관 | Piping |
| `AARCH` | 건축 | Architecture |
| `AFIRE` | 소방 | Fire Safety |
| `AQC`   | 범용QC | General QC |
| `AFREE` | (default) | Free Query |
