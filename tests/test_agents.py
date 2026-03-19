from __future__ import annotations

import sys
from pathlib import Path

import pytest

from talent_assignment.app_factory import create_service_app
from talent_assignment.mcp.client import InProcessMCPClient
from talent_assignment import service_runner


@pytest.mark.asyncio
async def test_graph_query_and_memory_agents(apps, repo_path: Path):
    indexer = InProcessMCPClient(apps["indexer"])
    graph_query = InProcessMCPClient(apps["graph_query"])
    memory = InProcessMCPClient(apps["memory"])

    await indexer.call_tool("index_repository", {"repository_path": str(repo_path)})

    matches = await graph_query.call_tool("find_entity", {"name": "FastAPI"})
    assert any(match["qualified_name"] == "app.main.FastAPI" for match in matches["matches"])

    dependencies = await graph_query.call_tool(
        "get_dependencies",
        {"entity_name": "app.main.create_app"},
    )
    dependency_names = {item["qualified_name"] for item in dependencies["dependencies"]}
    assert "app.routing.APIRouter" in dependency_names

    related = await graph_query.call_tool(
        "find_related",
        {"entity_name": "app.main.create_app", "relationship_type": "CALLS"},
    )
    assert any(item["qualified_name"] == "app.main.FastAPI" for item in related["related"])

    trace = await graph_query.call_tool("trace_imports", {"entity_name": "app.main"})
    assert trace["trace"]

    query_result = await graph_query.call_tool("execute_query", {"query": "MATCH (n) RETURN n LIMIT 2"})
    assert len(query_result["rows"]) == 2

    await memory.call_tool(
        "append_message",
        {"session_id": "s1", "role": "user", "content": "hello", "correlation_id": "cid-1"},
    )
    context = await memory.call_tool("get_session_context", {"session_id": "s1", "limit": 5})
    assert context["messages"][0]["content"] == "hello"

    await memory.call_tool(
        "cache_response",
        {"session_id": "s1", "cache_key": "k1", "payload": {"value": 1}},
    )
    cached = await memory.call_tool("get_cached_response", {"session_id": "s1", "cache_key": "k1"})
    assert cached["payload"] == {"value": 1}


@pytest.mark.asyncio
async def test_orchestrator_analysis_and_routing(apps):
    orchestrator = InProcessMCPClient(apps["orchestrator"])

    analysis = await orchestrator.call_tool(
        "analyze_query",
        {"query": "Compare FastAPI and AppFactory"},
    )
    assert "analysis" in analysis["intents"]
    assert analysis["entities"][:2] == ["AppFactory", "FastAPI"]

    routing = await orchestrator.call_tool("route_to_agents", {"analysis": analysis})
    assert routing["agents"] == ["code_analyst"]

    index_analysis = await orchestrator.call_tool(
        "analyze_query",
        {"query": "Reindex repository before answering"},
    )
    index_routing = await orchestrator.call_tool("route_to_agents", {"analysis": index_analysis})
    assert "indexer" in index_routing["agents"]


def test_create_service_app_and_runner(settings, monkeypatch):
    for service_name in ["gateway", "orchestrator", "indexer", "graph_query", "code_analyst", "memory"]:
        app = create_service_app(service_name, settings)
        assert app is not None

    captured = {}

    def fake_run(app, host, port):
        captured["app"] = app
        captured["host"] = host
        captured["port"] = port

    monkeypatch.setattr(service_runner, "get_settings", lambda: settings)
    monkeypatch.setattr(service_runner, "create_service_app", lambda service_name, settings: {"service": service_name})
    monkeypatch.setattr(service_runner.uvicorn, "run", fake_run)
    monkeypatch.setattr(sys, "argv", ["service_runner.py", "gateway"])

    service_runner.main()

    assert captured["host"] == settings.gateway.host
    assert captured["port"] == settings.gateway.port
    assert captured["app"] == {"service": "gateway"}
