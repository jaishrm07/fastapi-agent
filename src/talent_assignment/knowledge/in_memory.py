"""In-memory graph store used for tests and local development."""

from __future__ import annotations

import re
from collections import defaultdict, deque

from talent_assignment.knowledge.store import GraphStore
from talent_assignment.shared.exceptions import GraphQueryError
from talent_assignment.shared.models import GraphEdge, GraphNode, GraphStatistics, JsonDict


class InMemoryGraphStore(GraphStore):
    """Simple in-memory graph representation."""

    def __init__(self) -> None:
        self._nodes: dict[str, GraphNode] = {}
        self._edges: dict[str, GraphEdge] = {}
        self._outgoing: dict[str, set[str]] = defaultdict(set)
        self._incoming: dict[str, set[str]] = defaultdict(set)
        self._qualified_name_index: dict[str, str] = {}
        self._name_index: dict[str, set[str]] = defaultdict(set)

    async def clear(self) -> None:
        self._nodes.clear()
        self._edges.clear()
        self._outgoing.clear()
        self._incoming.clear()
        self._qualified_name_index.clear()
        self._name_index.clear()

    async def upsert_nodes(self, nodes: list[GraphNode]) -> None:
        for node in nodes:
            self._nodes[node.id] = node
            self._qualified_name_index[node.qualified_name] = node.id
            self._name_index[node.name.lower()].add(node.id)

    async def upsert_edges(self, edges: list[GraphEdge]) -> None:
        for edge in edges:
            self._edges[edge.id] = edge
            self._outgoing[edge.source].add(edge.id)
            self._incoming[edge.target].add(edge.id)

    async def get_node(self, node_id: str) -> GraphNode | None:
        return self._nodes.get(node_id)

    async def find_entities(
        self,
        name: str,
        node_types: list[str] | None = None,
        limit: int = 10,
    ) -> list[GraphNode]:
        lowered = name.lower()
        exact_ids = self._name_index.get(lowered, set())
        candidates = [self._nodes[node_id] for node_id in exact_ids]

        if not candidates:
            candidates = [
                node
                for node in self._nodes.values()
                if lowered in node.name.lower() or lowered in node.qualified_name.lower()
            ]

        if node_types:
            allowed = set(node_types)
            candidates = [node for node in candidates if node.type.value in allowed]

        return sorted(candidates, key=lambda node: node.qualified_name)[:limit]

    async def find_by_qualified_name(self, qualified_name: str) -> GraphNode | None:
        node_id = self._qualified_name_index.get(qualified_name)
        if node_id is None:
            return None
        return self._nodes.get(node_id)

    async def get_dependencies(self, node_id: str) -> list[GraphNode]:
        return self._nodes_for_edges(
            node_id=node_id,
            edge_ids=self._outgoing.get(node_id, set()),
            allow_types={"DEPENDS_ON", "IMPORTS", "CALLS"},
            direction="target",
        )

    async def get_dependents(self, node_id: str) -> list[GraphNode]:
        return self._nodes_for_edges(
            node_id=node_id,
            edge_ids=self._incoming.get(node_id, set()),
            allow_types={"DEPENDS_ON", "CALLS", "IMPORTS", "CONTAINS"},
            direction="source",
        )

    async def find_related(self, node_id: str, relationship_type: str) -> list[GraphNode]:
        return self._nodes_for_edges(
            node_id=node_id,
            edge_ids=self._outgoing.get(node_id, set()),
            allow_types={relationship_type},
            direction="target",
        )

    async def trace_imports(self, module_id: str) -> list[JsonDict]:
        if module_id not in self._nodes:
            raise GraphQueryError(f"Unknown module node: {module_id}")

        queue: deque[tuple[str, int]] = deque([(module_id, 0)])
        seen = {module_id}
        trace: list[JsonDict] = []

        while queue:
            current, depth = queue.popleft()
            for edge_id in sorted(self._outgoing.get(current, set())):
                edge = self._edges[edge_id]
                if edge.type.value != "IMPORTS":
                    continue
                target = self._nodes.get(edge.target)
                if target is None:
                    continue
                trace.append(
                    {
                        "source": self._nodes[current].qualified_name,
                        "target": target.qualified_name,
                        "depth": depth + 1,
                    },
                )
                if target.id not in seen:
                    seen.add(target.id)
                    queue.append((target.id, depth + 1))

        return trace

    async def execute_query(self, query: str, parameters: JsonDict | None = None) -> list[JsonDict]:
        parameters = parameters or {}
        normalized = " ".join(query.split())

        if normalized.upper().startswith("MATCH (N) RETURN N LIMIT"):
            match = re.search(r"LIMIT\s+(\d+)$", normalized, re.IGNORECASE)
            limit = int(match.group(1)) if match else 10
            return [{"node": node.model_dump(mode="json")} for node in list(self._nodes.values())[:limit]]

        if normalized.upper().startswith("MATCH (N {NAME: $NAME}) RETURN N"):
            name = str(parameters.get("name", ""))
            nodes = await self.find_entities(name=name, limit=25)
            return [{"node": node.model_dump(mode="json")} for node in nodes]

        match = re.match(
            r"MATCH\s+\(A\)-\[R:(?P<relationship>[A-Z_]+)\]->\(B\)\s+WHERE\s+A\.NAME\s*=\s*\$NAME\s+RETURN\s+A,\s*R,\s*B",
            normalized,
            re.IGNORECASE,
        )
        if match:
            relationship = match.group("relationship").upper()
            name = str(parameters.get("name", ""))
            nodes = await self.find_entities(name=name, limit=10)
            results: list[JsonDict] = []
            for node in nodes:
                related = await self.find_related(node.id, relationship)
                for candidate in related:
                    results.append(
                        {
                            "a": node.model_dump(mode="json"),
                            "r": relationship,
                            "b": candidate.model_dump(mode="json"),
                        },
                    )
            return results

        raise GraphQueryError(
            "In-memory store supports only a constrained Cypher subset for safety.",
        )

    async def get_statistics(self) -> GraphStatistics:
        nodes_by_type: dict[str, int] = defaultdict(int)
        edges_by_type: dict[str, int] = defaultdict(int)
        for node in self._nodes.values():
            nodes_by_type[node.type.value] += 1
        for edge in self._edges.values():
            edges_by_type[edge.type.value] += 1
        return GraphStatistics(
            total_nodes=len(self._nodes),
            total_edges=len(self._edges),
            nodes_by_type=dict(nodes_by_type),
            edges_by_type=dict(edges_by_type),
        )

    async def all_nodes(self) -> list[GraphNode]:
        return list(self._nodes.values())

    async def all_edges(self) -> list[GraphEdge]:
        return list(self._edges.values())

    def _nodes_for_edges(
        self,
        node_id: str,
        edge_ids: set[str],
        allow_types: set[str],
        direction: str,
    ) -> list[GraphNode]:
        related: list[GraphNode] = []
        for edge_id in sorted(edge_ids):
            edge = self._edges[edge_id]
            if edge.type.value not in allow_types:
                continue
            related_id = edge.target if direction == "target" else edge.source
            if related_id == node_id:
                continue
            node = self._nodes.get(related_id)
            if node is not None:
                related.append(node)
        return related
