"""Application factory for agents and gateway."""

from __future__ import annotations

from fastapi import FastAPI

from talent_assignment.agents.code_analyst import CodeAnalystAgent
from talent_assignment.agents.graph_query import GraphQueryAgent
from talent_assignment.agents.indexer import IndexerAgent
from talent_assignment.agents.memory import MemoryAgent
from talent_assignment.agents.orchestrator import OrchestratorAgent
from talent_assignment.analysis.code_analysis import RepositoryCodeAnalyzer
from talent_assignment.gateway.app import create_gateway_app
from talent_assignment.indexing.ast_parser import PythonASTParser
from talent_assignment.indexing.repository_indexer import RepositoryIndexer
from talent_assignment.mcp.client import InProcessMCPClient, ServiceRegistry
from talent_assignment.mcp.server import create_mcp_app
from talent_assignment.memory.store import InMemoryMemoryStore, MemoryStore
from talent_assignment.shared.config import AppSettings, get_settings
from talent_assignment.shared.dependencies import build_graph_store, build_http_service_registry


AGENT_SERVICES = ["indexer", "graph_query", "code_analyst", "memory"]


def create_service_app(service_name: str, settings: AppSettings | None = None) -> FastAPI:
    """Create a single service application for standalone deployment."""

    settings = settings or get_settings()
    graph_store = build_graph_store(settings)
    parser = PythonASTParser()
    indexer = RepositoryIndexer(graph_store=graph_store, parser=parser)
    analyzer = RepositoryCodeAnalyzer(graph_store=graph_store, parser=parser)
    memory_store = InMemoryMemoryStore()

    if service_name == "gateway":
        registry = build_http_service_registry(settings, ["orchestrator", *AGENT_SERVICES])
        return create_gateway_app(registry=registry, settings=settings)
    if service_name == "orchestrator":
        registry = build_http_service_registry(settings, AGENT_SERVICES)
        return create_mcp_app(OrchestratorAgent(registry=registry, settings=settings), settings.log_level)
    if service_name == "indexer":
        return create_mcp_app(IndexerAgent(indexer=indexer, repository_settings=settings.repository), settings.log_level)
    if service_name == "graph_query":
        return create_mcp_app(GraphQueryAgent(graph_store=graph_store), settings.log_level)
    if service_name == "code_analyst":
        return create_mcp_app(CodeAnalystAgent(analyzer=analyzer), settings.log_level)
    if service_name == "memory":
        return create_mcp_app(MemoryAgent(memory_store=memory_store), settings.log_level)
    raise ValueError(f"Unknown service: {service_name}")


def create_inprocess_stack(
    settings: AppSettings | None = None,
    memory_store: MemoryStore | None = None,
) -> dict[str, FastAPI]:
    """Create a fully in-process stack for tests and local smoke checks."""

    settings = settings or get_settings()
    graph_store = build_graph_store(settings)
    parser = PythonASTParser()
    indexer = RepositoryIndexer(graph_store=graph_store, parser=parser)
    analyzer = RepositoryCodeAnalyzer(graph_store=graph_store, parser=parser)
    memory_store = memory_store or InMemoryMemoryStore()

    apps: dict[str, FastAPI] = {}
    apps["indexer"] = create_mcp_app(
        IndexerAgent(indexer=indexer, repository_settings=settings.repository),
        settings.log_level,
    )
    apps["graph_query"] = create_mcp_app(GraphQueryAgent(graph_store=graph_store), settings.log_level)
    apps["code_analyst"] = create_mcp_app(CodeAnalystAgent(analyzer=analyzer), settings.log_level)
    apps["memory"] = create_mcp_app(MemoryAgent(memory_store=memory_store), settings.log_level)

    registry = ServiceRegistry(
        {
            service_name: InProcessMCPClient(app)
            for service_name, app in apps.items()
        },
    )

    apps["orchestrator"] = create_mcp_app(OrchestratorAgent(registry=registry, settings=settings), settings.log_level)
    registry = ServiceRegistry(
        {
            **{service_name: InProcessMCPClient(app) for service_name, app in apps.items()},
            "orchestrator": InProcessMCPClient(apps["orchestrator"]),
        },
    )
    apps["gateway"] = create_gateway_app(registry=registry, settings=settings)
    return apps
