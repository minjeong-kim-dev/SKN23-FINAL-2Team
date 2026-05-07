import pytest

from backend.services import agent_service as agent_service_module
from backend.services.agent_service import AgentService


class _FakeResult:
    def scalar_one_or_none(self):
        return "session-1"


class _FakeDb:
    async def execute(self, *args, **kwargs):
        return _FakeResult()


class _FakeSessionLocal:
    async def __aenter__(self):
        return _FakeDb()

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeGraph:
    async def astream(self, state):
        yield {
            "chat": {
                "review_result": {"final_message": "저장된 답변"},
                "response_meta": {"invoked_workflow": []},
            }
        }


class _FakeGraphWithMemory:
    async def astream(self, state):
        yield {
            "chat": {
                "review_result": {"final_message": "메모리 답변"},
                "response_meta": {"invoked_workflow": []},
                "summary_text": "그래프 누적 요약",
                "recent_chat": "그래프 최근 대화",
            }
        }


@pytest.mark.asyncio
async def test_chat_persists_first_free_query_when_memory_empty(monkeypatch):
    saved_messages = []
    recent_updates = []
    summary_updates = []

    monkeypatch.setattr(agent_service_module, "SessionLocal", lambda: _FakeSessionLocal())
    async def fake_load_session_memory(db, session_id):
        return {"summary_text": "", "recent_chat": ""}

    async def fake_emit_pipeline_step(**kwargs):
        return kwargs["last_t"]

    monkeypatch.setattr(agent_service_module, "load_session_memory", fake_load_session_memory)

    async def fake_append_chat_message(db, session_id, role, content, **kwargs):
        saved_messages.append((session_id, role, content))
        return f"msg-{len(saved_messages)}"

    async def fake_update_recent_chat(db, session_id, recent_chat):
        recent_updates.append((session_id, recent_chat))

    async def fake_update_summary_text(db, session_id, summary_text):
        summary_updates.append((session_id, summary_text))

    monkeypatch.setattr(agent_service_module, "append_chat_message", fake_append_chat_message)
    monkeypatch.setattr(agent_service_module, "update_recent_chat", fake_update_recent_chat)
    monkeypatch.setattr(agent_service_module, "update_summary_text", fake_update_summary_text)
    monkeypatch.setattr(agent_service_module, "emit_pipeline_step", fake_emit_pipeline_step)
    monkeypatch.setattr(AgentService, "_get_domain_graph", lambda self, domain: _FakeGraph())

    result = await AgentService().chat("pipe", "session-1", "자유질의 테스트")

    assert result["message"] == "저장된 답변"
    assert saved_messages == [
        ("session-1", "user", "자유질의 테스트"),
        ("session-1", "assistant", "저장된 답변"),
    ]
    assert recent_updates
    assert summary_updates


@pytest.mark.asyncio
async def test_chat_uses_graph_memory_without_second_rollup(monkeypatch):
    recent_updates = []
    summary_updates = []

    monkeypatch.setattr(agent_service_module, "SessionLocal", lambda: _FakeSessionLocal())

    async def fake_load_session_memory(db, session_id):
        return {"summary_text": "기존 요약", "recent_chat": "기존 최근"}

    async def fake_emit_pipeline_step(**kwargs):
        return kwargs["last_t"]

    async def fake_append_chat_message(db, session_id, role, content, **kwargs):
        return f"msg-{role}"

    async def fake_update_recent_chat(db, session_id, recent_chat):
        recent_updates.append(recent_chat)

    async def fake_update_summary_text(db, session_id, summary_text):
        summary_updates.append(summary_text)

    async def fail_compress_memory(*args, **kwargs):
        raise AssertionError("compress_memory should not be called when graph memory changed")

    monkeypatch.setattr(agent_service_module, "load_session_memory", fake_load_session_memory)
    monkeypatch.setattr(agent_service_module, "append_chat_message", fake_append_chat_message)
    monkeypatch.setattr(agent_service_module, "update_recent_chat", fake_update_recent_chat)
    monkeypatch.setattr(agent_service_module, "update_summary_text", fake_update_summary_text)
    monkeypatch.setattr(agent_service_module, "emit_pipeline_step", fake_emit_pipeline_step)
    monkeypatch.setattr(agent_service_module, "compress_memory", fail_compress_memory)
    monkeypatch.setattr(AgentService, "_get_domain_graph", lambda self, domain: _FakeGraphWithMemory())

    result = await AgentService().chat("pipe", "session-1", "메모리 테스트")

    assert result["message"] == "메모리 답변"
    assert recent_updates == ["그래프 최근 대화"]
    assert summary_updates == ["그래프 누적 요약"]
