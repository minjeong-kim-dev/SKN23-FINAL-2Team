from unittest.mock import AsyncMock

import pytest

from backend.core.socket_manager import ConnectionManager


@pytest.mark.asyncio
async def test_send_to_group_returns_sent_count_and_drops_dead_connections():
    manager = ConnectionManager()
    alive = AsyncMock()
    dead = AsyncMock()
    dead.send_json.side_effect = RuntimeError("closed")
    manager.active_connections["cad"] = [alive, dead]

    sent = await manager.send_to_group({"action": "EXTRACT_DATA"}, "cad")

    assert sent == 1
    alive.send_json.assert_awaited_once()
    assert manager.active_connections["cad"] == [alive]


@pytest.mark.asyncio
async def test_send_to_group_returns_zero_when_group_empty():
    manager = ConnectionManager()

    sent = await manager.send_to_group({"action": "EXTRACT_DATA"}, "cad")

    assert sent == 0
