"""Abstract graph store API."""

from __future__ import annotations

import abc

from talent_assignment.shared.models import GraphEdge, GraphNode, GraphStatistics, JsonDict


class GraphStore(abc.ABC):
    """Storage abstraction for the shared knowledge graph."""

    @abc.abstractmethod
    async def clear(self) -> None:
        raise NotImplementedError

    @abc.abstractmethod
    async def upsert_nodes(self, nodes: list[GraphNode]) -> None:
        raise NotImplementedError

    @abc.abstractmethod
    async def upsert_edges(self, edges: list[GraphEdge]) -> None:
        raise NotImplementedError

    @abc.abstractmethod
    async def get_node(self, node_id: str) -> GraphNode | None:
        raise NotImplementedError

    @abc.abstractmethod
    async def find_entities(
        self,
        name: str,
        node_types: list[str] | None = None,
        limit: int = 10,
    ) -> list[GraphNode]:
        raise NotImplementedError

    @abc.abstractmethod
    async def find_by_qualified_name(self, qualified_name: str) -> GraphNode | None:
        raise NotImplementedError

    @abc.abstractmethod
    async def get_dependencies(self, node_id: str) -> list[GraphNode]:
        raise NotImplementedError

    @abc.abstractmethod
    async def get_dependents(self, node_id: str) -> list[GraphNode]:
        raise NotImplementedError

    @abc.abstractmethod
    async def find_related(self, node_id: str, relationship_type: str) -> list[GraphNode]:
        raise NotImplementedError

    @abc.abstractmethod
    async def trace_imports(self, module_id: str) -> list[JsonDict]:
        raise NotImplementedError

    @abc.abstractmethod
    async def execute_query(self, query: str, parameters: JsonDict | None = None) -> list[JsonDict]:
        raise NotImplementedError

    @abc.abstractmethod
    async def get_statistics(self) -> GraphStatistics:
        raise NotImplementedError

    @abc.abstractmethod
    async def all_nodes(self) -> list[GraphNode]:
        raise NotImplementedError

    @abc.abstractmethod
    async def all_edges(self) -> list[GraphEdge]:
        raise NotImplementedError
