"""Dependency factory helpers."""

from __future__ import annotations

from talent_assignment.knowledge.in_memory import InMemoryGraphStore
from talent_assignment.knowledge.neo4j_store import Neo4jGraphStore
from talent_assignment.knowledge.store import GraphStore
from talent_assignment.mcp.client import HTTPMCPClient, ServiceRegistry
from talent_assignment.shared.config import AppSettings


def build_graph_store(settings: AppSettings) -> GraphStore:
    """Create the configured graph backend."""

    if settings.graph_backend == "neo4j" or settings.neo4j.enabled:
        return Neo4jGraphStore(settings.neo4j)
    return InMemoryGraphStore()


def build_http_service_registry(settings: AppSettings, services: list[str]) -> ServiceRegistry:
    """Build an HTTP registry for inter-service communication."""

    clients = {}
    for service_name in services:
        service_settings = settings.service_settings(service_name)
        clients[service_name] = HTTPMCPClient(
            base_url=service_settings.base_url,
            timeout_seconds=service_settings.timeout_seconds,
        )
    return ServiceRegistry(clients)
