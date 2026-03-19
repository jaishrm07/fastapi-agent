from __future__ import annotations

import json
from pathlib import Path

import pytest


@pytest.mark.asyncio
async def test_gateway_indexes_and_answers_query(gateway_client, repo_path: Path):
    index_response = await gateway_client.post(
        "/api/index",
        json={"repository_path": str(repo_path)},
    )
    assert index_response.status_code == 200
    index_payload = index_response.json()
    assert index_payload["status"] == "completed"

    chat_response = await gateway_client.post(
        "/api/chat",
        json={"session_id": "session-1", "message": "Explain app.main.create_app"},
    )
    assert chat_response.status_code == 200
    payload = chat_response.json()
    assert payload["cached"] is False
    assert "app.main.create_app" in payload["response"]
    assert any(result["agent"] == "code_analyst" for result in payload["agent_outputs"])

    cached_response = await gateway_client.post(
        "/api/chat",
        json={"session_id": "session-1", "message": "Explain app.main.create_app"},
    )
    assert cached_response.status_code == 200
    assert cached_response.json()["cached"] is True


@pytest.mark.asyncio
async def test_gateway_streaming_and_statistics(gateway_client, repo_path: Path):
    await gateway_client.post("/api/index", json={"repository_path": str(repo_path)})

    async with gateway_client.stream(
        "POST",
        "/api/chat",
        json={"session_id": "stream-session", "message": "Explain app.main.AppFactory", "stream": True},
    ) as response:
        assert response.status_code == 200
        lines = [json.loads(line) async for line in response.aiter_lines() if line]

    assert any(item["type"] == "chunk" for item in lines)
    assert lines[-1]["type"] == "final"

    stats_response = await gateway_client.get("/api/graph/statistics")
    assert stats_response.status_code == 200
    stats = stats_response.json()
    assert stats["total_nodes"] > 0

    health_response = await gateway_client.get("/api/agents/health")
    assert health_response.status_code == 200
    health = health_response.json()
    assert health["orchestrator"]["status"] in {"ok", "degraded"}
    assert health["gateway"]["status"] == "ok"


def test_websocket_chat(gateway_test_client, repo_path: Path):
    index_response = gateway_test_client.post("/api/index", json={"repository_path": str(repo_path)})
    assert index_response.status_code == 200

    with gateway_test_client.websocket_connect("/ws/chat") as websocket:
        websocket.send_json(
            {"session_id": "ws-session", "message": "Explain app.main.create_app", "stream": False},
        )
        chunks = []
        while True:
            payload = websocket.receive_json()
            chunks.append(payload)
            if payload["type"] == "final":
                break

    assert any(item["type"] == "chunk" for item in chunks)
    assert chunks[-1]["payload"]["cached"] is False
