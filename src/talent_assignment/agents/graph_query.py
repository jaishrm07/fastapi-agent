"""Graph query MCP agent."""

from __future__ import annotations

from pydantic import BaseModel, Field

from talent_assignment.knowledge.store import GraphStore
from talent_assignment.mcp.server import BaseMCPAgent, EmptyArgs
from talent_assignment.shared.models import ServiceHealth


class FindEntityArgs(BaseModel):
    name: str
    node_types: list[str] | None = None
    limit: int = 10


class EntityArgs(BaseModel):
    entity_name: str


class FindRelatedArgs(BaseModel):
    entity_name: str
    relationship_type: str


class ExecuteQueryArgs(BaseModel):
    query: str
    parameters: dict = Field(default_factory=dict)


class GraphQueryAgent(BaseMCPAgent):
    """Agent responsible for traversing the knowledge graph."""

    def __init__(self, graph_store: GraphStore) -> None:
        super().__init__(
            name="graph_query",
            description="Query and traverse the shared FastAPI knowledge graph.",
        )
        self.graph_store = graph_store
        self.register_tool("find_entity", "Find matching graph entities by name.", FindEntityArgs, self.find_entity)
        self.register_tool("get_dependencies", "Find what an entity depends on.", EntityArgs, self.get_dependencies)
        self.register_tool("get_dependents", "Find what depends on an entity.", EntityArgs, self.get_dependents)
        self.register_tool("trace_imports", "Trace import relationships for a module.", EntityArgs, self.trace_imports)
        self.register_tool("find_related", "Find related entities by relationship type.", FindRelatedArgs, self.find_related)
        self.register_tool("execute_query", "Execute a constrained custom graph query.", ExecuteQueryArgs, self.execute_query)
        self.register_tool("get_statistics", "Return graph statistics.", EmptyArgs, self.get_statistics)

    async def health(self) -> ServiceHealth:
        stats = await self.graph_store.get_statistics()
        return ServiceHealth(service=self.name, status="ok", details=stats.model_dump(mode="json"))

    async def find_entity(self, args: FindEntityArgs) -> dict:
        nodes = await self.graph_store.find_entities(args.name, args.node_types, args.limit)
        return {"matches": [node.model_dump(mode="json") for node in nodes]}

    async def get_dependencies(self, args: EntityArgs) -> dict:
        node = await self._resolve(args.entity_name)
        dependencies = await self.graph_store.get_dependencies(node.id)
        return {
            "entity": node.qualified_name,
            "dependencies": [candidate.model_dump(mode="json") for candidate in dependencies],
        }

    async def get_dependents(self, args: EntityArgs) -> dict:
        node = await self._resolve(args.entity_name)
        dependents = await self.graph_store.get_dependents(node.id)
        return {
            "entity": node.qualified_name,
            "dependents": [candidate.model_dump(mode="json") for candidate in dependents],
        }

    async def trace_imports(self, args: EntityArgs) -> dict:
        node = await self._resolve(args.entity_name)
        trace = await self.graph_store.trace_imports(node.id)
        return {"entity": node.qualified_name, "trace": trace}

    async def find_related(self, args: FindRelatedArgs) -> dict:
        node = await self._resolve(args.entity_name)
        related = await self.graph_store.find_related(node.id, args.relationship_type.upper())
        return {
            "entity": node.qualified_name,
            "relationship_type": args.relationship_type.upper(),
            "related": [candidate.model_dump(mode="json") for candidate in related],
        }

    async def execute_query(self, args: ExecuteQueryArgs) -> dict:
        rows = await self.graph_store.execute_query(args.query, args.parameters)
        return {"rows": rows}

    async def get_statistics(self, _: EmptyArgs) -> dict:
        return (await self.graph_store.get_statistics()).model_dump(mode="json")

    async def _resolve(self, entity_name: str):
        node = await self.graph_store.find_by_qualified_name(entity_name)
        if node is not None:
            return node
        matches = await self.graph_store.find_entities(entity_name, limit=1)
        if not matches:
            raise ValueError(f"Entity not found: {entity_name}")
        return matches[0]
