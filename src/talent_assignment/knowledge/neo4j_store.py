"""Neo4j-backed graph store."""

from __future__ import annotations

from talent_assignment.knowledge.store import GraphStore
from talent_assignment.shared.config import Neo4jSettings
from talent_assignment.shared.models import GraphEdge, GraphNode, GraphStatistics, JsonDict


class Neo4jGraphStore(GraphStore):
    """Thin Neo4j adapter implementing the graph store interface."""

    def __init__(self, settings: Neo4jSettings) -> None:
        from neo4j import AsyncGraphDatabase

        self._driver = AsyncGraphDatabase.driver(
            settings.uri,
            auth=(settings.username, settings.password),
        )
        self._database = settings.database

    async def clear(self) -> None:
        await self._run_write("MATCH (n) DETACH DELETE n")

    async def upsert_nodes(self, nodes: list[GraphNode]) -> None:
        query = """
        UNWIND $nodes AS node
        MERGE (n:Entity {id: node.id})
        SET n += node
        """
        await self._run_write(query, {"nodes": [node.model_dump(mode="json") for node in nodes]})

    async def upsert_edges(self, edges: list[GraphEdge]) -> None:
        query = """
        UNWIND $edges AS edge
        MATCH (source:Entity {id: edge.source})
        MATCH (target:Entity {id: edge.target})
        MERGE (source)-[r:RELATED {id: edge.id}]->(target)
        SET r.type = edge.type, r.metadata = edge.metadata
        """
        await self._run_write(query, {"edges": [edge.model_dump(mode="json") for edge in edges]})

    async def get_node(self, node_id: str) -> GraphNode | None:
        rows = await self._run_read(
            "MATCH (n:Entity {id: $node_id}) RETURN n LIMIT 1",
            {"node_id": node_id},
        )
        if not rows:
            return None
        return GraphNode.model_validate(rows[0]["n"])

    async def find_entities(
        self,
        name: str,
        node_types: list[str] | None = None,
        limit: int = 10,
    ) -> list[GraphNode]:
        query = """
        MATCH (n:Entity)
        WHERE toLower(n.name) CONTAINS toLower($name)
           OR toLower(n.qualified_name) CONTAINS toLower($name)
        """
        if node_types:
            query += " AND n.type IN $node_types"
        query += " RETURN n ORDER BY n.qualified_name LIMIT $limit"
        rows = await self._run_read(
            query,
            {"name": name, "node_types": node_types or [], "limit": limit},
        )
        return [GraphNode.model_validate(row["n"]) for row in rows]

    async def find_by_qualified_name(self, qualified_name: str) -> GraphNode | None:
        rows = await self._run_read(
            "MATCH (n:Entity {qualified_name: $qualified_name}) RETURN n LIMIT 1",
            {"qualified_name": qualified_name},
        )
        if not rows:
            return None
        return GraphNode.model_validate(rows[0]["n"])

    async def get_dependencies(self, node_id: str) -> list[GraphNode]:
        rows = await self._run_read(
            """
            MATCH (:Entity {id: $node_id})-[r:RELATED]->(target:Entity)
            WHERE r.type IN ['DEPENDS_ON', 'IMPORTS', 'CALLS']
            RETURN target
            """,
            {"node_id": node_id},
        )
        return [GraphNode.model_validate(row["target"]) for row in rows]

    async def get_dependents(self, node_id: str) -> list[GraphNode]:
        rows = await self._run_read(
            """
            MATCH (source:Entity)-[r:RELATED]->(:Entity {id: $node_id})
            WHERE r.type IN ['DEPENDS_ON', 'IMPORTS', 'CALLS', 'CONTAINS']
            RETURN source
            """,
            {"node_id": node_id},
        )
        return [GraphNode.model_validate(row["source"]) for row in rows]

    async def find_related(self, node_id: str, relationship_type: str) -> list[GraphNode]:
        rows = await self._run_read(
            """
            MATCH (:Entity {id: $node_id})-[r:RELATED]->(target:Entity)
            WHERE r.type = $relationship_type
            RETURN target
            """,
            {"node_id": node_id, "relationship_type": relationship_type},
        )
        return [GraphNode.model_validate(row["target"]) for row in rows]

    async def trace_imports(self, module_id: str) -> list[JsonDict]:
        rows = await self._run_read(
            """
            MATCH path = (:Entity {id: $module_id})-[:RELATED*1..5]->(target:Entity)
            WHERE ALL(rel IN relationships(path) WHERE rel.type = 'IMPORTS')
            RETURN [node IN nodes(path) | node.qualified_name] AS nodes, length(path) AS depth
            """,
            {"module_id": module_id},
        )
        return [{"path": row["nodes"], "depth": row["depth"]} for row in rows]

    async def execute_query(self, query: str, parameters: JsonDict | None = None) -> list[JsonDict]:
        return await self._run_read(query, parameters or {})

    async def get_statistics(self) -> GraphStatistics:
        rows = await self._run_read(
            """
            MATCH (n:Entity)
            OPTIONAL MATCH ()-[r:RELATED]->()
            RETURN count(DISTINCT n) AS total_nodes, count(DISTINCT r) AS total_edges
            """,
        )
        row = rows[0] if rows else {"total_nodes": 0, "total_edges": 0}
        return GraphStatistics(
            total_nodes=row["total_nodes"],
            total_edges=row["total_edges"],
        )

    async def all_nodes(self) -> list[GraphNode]:
        rows = await self._run_read("MATCH (n:Entity) RETURN n")
        return [GraphNode.model_validate(row["n"]) for row in rows]

    async def all_edges(self) -> list[GraphEdge]:
        rows = await self._run_read(
            "MATCH (source:Entity)-[r:RELATED]->(target:Entity) RETURN r, source.id AS source, target.id AS target",
        )
        edges: list[GraphEdge] = []
        for row in rows:
            relationship = dict(row["r"])
            relationship["source"] = row["source"]
            relationship["target"] = row["target"]
            edges.append(GraphEdge.model_validate(relationship))
        return edges

    async def close(self) -> None:
        await self._driver.close()

    async def _run_write(self, query: str, parameters: JsonDict | None = None) -> None:
        async with self._driver.session(database=self._database) as session:
            await session.run(query, parameters or {})

    async def _run_read(self, query: str, parameters: JsonDict | None = None) -> list[JsonDict]:
        async with self._driver.session(database=self._database) as session:
            result = await session.run(query, parameters or {})
            return [record.data() async for record in result]
