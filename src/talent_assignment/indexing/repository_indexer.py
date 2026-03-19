"""Repository indexing service."""

from __future__ import annotations

import asyncio
import logging
import subprocess
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path

from talent_assignment.indexing.ast_parser import PythonASTParser
from talent_assignment.indexing.models import CallableExtraction, ClassExtraction, ModuleExtraction
from talent_assignment.knowledge.store import GraphStore
from talent_assignment.shared.exceptions import IndexingError
from talent_assignment.shared.models import (
    GraphEdge,
    GraphNode,
    GraphStatistics,
    IndexJob,
    IndexJobStatus,
    NodeType,
    RelationshipType,
)

logger = logging.getLogger(__name__)


def make_node_id(node_type: NodeType, qualified_name: str) -> str:
    """Create a stable graph node identifier."""

    return f"{node_type.value}:{qualified_name}"


def make_edge_id(source: str, relationship_type: RelationshipType, target: str) -> str:
    """Create a stable graph edge identifier."""

    return f"{source}:{relationship_type.value}:{target}"


class RepositoryIndexer:
    """Indexes Python repositories into a graph store."""

    def __init__(self, graph_store: GraphStore, parser: PythonASTParser | None = None) -> None:
        self.graph_store = graph_store
        self.parser = parser or PythonASTParser()
        self.jobs: dict[str, IndexJob] = {}

    async def index_repository(
        self,
        repository_path: str,
        clear_existing: bool = True,
        changed_files: list[str] | None = None,
    ) -> IndexJob:
        repo_path = Path(repository_path)
        if not repo_path.exists():
            raise IndexingError(f"Repository path does not exist: {repository_path}")

        job = IndexJob(
            repository_path=str(repo_path),
            status=IndexJobStatus.running,
            started_at=datetime.now(timezone.utc),
        )
        self.jobs[job.job_id] = job

        if clear_existing:
            await self.graph_store.clear()

        try:
            python_files = self._python_files(repo_path, changed_files)
            job.total_files = len(python_files)
            modules = [self.parser.parse_file(str(path), str(repo_path)) for path in python_files]
            nodes, edges = self._graph_documents(modules)
            await self.graph_store.upsert_nodes(nodes)
            await self.graph_store.upsert_edges(edges)
            await self._resolve_calls(modules)

            job.files_processed = len(python_files)
            job.status = IndexJobStatus.completed
            job.finished_at = datetime.now(timezone.utc)
            job.statistics = await self.graph_store.get_statistics()
            return job
        except Exception as exc:
            job.status = IndexJobStatus.failed
            job.finished_at = datetime.now(timezone.utc)
            job.errors.append(str(exc))
            if isinstance(exc, IndexingError):
                raise
            raise IndexingError(f"Repository indexing failed: {exc}") from exc

    async def index_file(self, file_path: str, repository_path: str) -> GraphStatistics:
        path = Path(file_path)
        if not path.exists():
            raise IndexingError(f"File does not exist: {file_path}")
        module = self.parser.parse_file(str(path), repository_path)
        nodes, edges = self._graph_documents([module])
        await self.graph_store.upsert_nodes(nodes)
        await self.graph_store.upsert_edges(edges)
        await self._resolve_calls([module])
        return await self.graph_store.get_statistics()

    async def clone_repository(self, repository_url: str, destination_path: str, branch: str = "master") -> str:
        destination = Path(destination_path)
        if destination.exists() and any(destination.iterdir()):
            return str(destination)

        destination.parent.mkdir(parents=True, exist_ok=True)
        command = ["git", "clone", "--depth", "1", "--branch", branch, repository_url, str(destination)]
        await asyncio.to_thread(subprocess.run, command, check=True, capture_output=True, text=True)
        return str(destination)

    def get_index_status(self, job_id: str) -> IndexJob:
        try:
            return self.jobs[job_id]
        except KeyError as exc:
            raise IndexingError(f"Unknown job id: {job_id}") from exc

    def parse_python_ast(self, source: str) -> str:
        return self.parser.parse_source(source=source, file_path="<inline>", module_name="inline").ast_dump

    def extract_entities(self, source: str, module_name: str = "inline", file_path: str = "<inline>") -> ModuleExtraction:
        return self.parser.parse_source(source=source, file_path=file_path, module_name=module_name)

    def _python_files(self, repo_path: Path, changed_files: list[str] | None = None) -> list[Path]:
        if changed_files:
            return sorted(repo_path / path for path in changed_files if path.endswith(".py"))
        return sorted(path for path in repo_path.rglob("*.py") if "__pycache__" not in path.parts)

    def _graph_documents(self, modules: Iterable[ModuleExtraction]) -> tuple[list[GraphNode], list[GraphEdge]]:
        nodes: list[GraphNode] = []
        edges: list[GraphEdge] = []

        for module in modules:
            file_node = GraphNode(
                id=make_node_id(NodeType.file, module.file_path),
                type=NodeType.file,
                name=Path(module.file_path).name,
                qualified_name=module.file_path,
                metadata={"module_name": module.module_name},
            )
            module_node = GraphNode(
                id=make_node_id(NodeType.module, module.module_name),
                type=NodeType.module,
                name=module.module_name.split(".")[-1] or module.module_name,
                qualified_name=module.module_name,
                location={"file_path": module.file_path},
                docstring=module.docstring,
            )
            nodes.extend([file_node, module_node])
            edges.append(
                self._edge(file_node.id, RelationshipType.contains, module_node.id),
            )

            if module.docstring:
                doc_node = GraphNode(
                    id=make_node_id(NodeType.docstring, f"{module.module_name}.__doc__"),
                    type=NodeType.docstring,
                    name="__doc__",
                    qualified_name=f"{module.module_name}.__doc__",
                    docstring=module.docstring,
                    metadata={"text": module.docstring},
                )
                nodes.append(doc_node)
                edges.append(self._edge(module_node.id, RelationshipType.documented_by, doc_node.id))

            for import_item in module.imports:
                import_node = GraphNode(
                    id=make_node_id(NodeType.import_, import_item.qualified_name),
                    type=NodeType.import_,
                    name=import_item.name,
                    qualified_name=import_item.qualified_name,
                    location=import_item.location,
                    metadata={"module": import_item.module, "alias": import_item.alias},
                )
                nodes.append(import_node)
                edges.append(self._edge(module_node.id, RelationshipType.imports, import_node.id))
                edges.append(self._edge(module_node.id, RelationshipType.depends_on, import_node.id))

            for function in module.functions:
                function_nodes, function_edges = self._callable_documents(function, module_node.id)
                nodes.extend(function_nodes)
                edges.extend(function_edges)

            for class_item in module.classes:
                class_node = GraphNode(
                    id=make_node_id(NodeType.class_, class_item.qualified_name),
                    type=NodeType.class_,
                    name=class_item.name,
                    qualified_name=class_item.qualified_name,
                    location=class_item.location,
                    docstring=class_item.docstring,
                    metadata={"bases": class_item.bases},
                )
                nodes.append(class_node)
                edges.append(self._edge(module_node.id, RelationshipType.contains, class_node.id))

                if class_item.docstring:
                    doc_node = GraphNode(
                        id=make_node_id(NodeType.docstring, f"{class_item.qualified_name}.__doc__"),
                        type=NodeType.docstring,
                        name="__doc__",
                        qualified_name=f"{class_item.qualified_name}.__doc__",
                        docstring=class_item.docstring,
                        metadata={"text": class_item.docstring},
                    )
                    nodes.append(doc_node)
                    edges.append(self._edge(class_node.id, RelationshipType.documented_by, doc_node.id))

                for base in class_item.bases:
                    base_node = GraphNode(
                        id=make_node_id(NodeType.class_, base),
                        type=NodeType.class_,
                        name=base.split(".")[-1],
                        qualified_name=base,
                        metadata={"synthetic": True},
                    )
                    nodes.append(base_node)
                    edges.append(self._edge(class_node.id, RelationshipType.inherits_from, base_node.id))
                    edges.append(self._edge(class_node.id, RelationshipType.depends_on, base_node.id))

                decorator_nodes, decorator_edges = self._decorator_documents(class_node.id, class_item.decorators)
                nodes.extend(decorator_nodes)
                edges.extend(decorator_edges)

                for method in class_item.methods:
                    method_nodes, method_edges = self._callable_documents(method, class_node.id)
                    nodes.extend(method_nodes)
                    edges.extend(method_edges)

        return nodes, self._dedupe_edges(edges)

    async def _resolve_calls(self, modules: list[ModuleExtraction]) -> None:
        resolved_edges: list[GraphEdge] = []
        for module in modules:
            for callable_item in [*module.functions, *self._iter_methods(module.classes)]:
                source_id = make_node_id(
                    NodeType.method if callable_item.kind == "method" else NodeType.function,
                    callable_item.qualified_name,
                )
                for call_name in callable_item.calls:
                    candidate = await self._resolve_call_target(module, callable_item, call_name)
                    if candidate is None:
                        continue
                    resolved_edges.append(self._edge(source_id, RelationshipType.calls, candidate.id))
                    resolved_edges.append(self._edge(source_id, RelationshipType.depends_on, candidate.id))
        await self.graph_store.upsert_edges(self._dedupe_edges(resolved_edges))

    async def _resolve_call_target(
        self,
        module: ModuleExtraction,
        callable_item: CallableExtraction,
        call_name: str,
    ) -> GraphNode | None:
        local_candidates = [
            f"{module.module_name}.{call_name}",
            f"{module.module_name}.{call_name.split('.')[-1]}",
        ]
        if callable_item.class_name:
            local_candidates.insert(0, f"{module.module_name}.{callable_item.class_name}.{call_name}")
            local_candidates.insert(1, f"{module.module_name}.{callable_item.class_name}.{call_name.split('.')[-1]}")

        for qualified_name in local_candidates:
            node = await self.graph_store.find_by_qualified_name(qualified_name)
            if node is not None:
                return node

        candidates = await self.graph_store.find_entities(call_name.split(".")[-1], limit=5)
        return candidates[0] if candidates else None

    def _callable_documents(
        self,
        callable_item: CallableExtraction,
        parent_id: str,
    ) -> tuple[list[GraphNode], list[GraphEdge]]:
        node_type = NodeType.method if callable_item.kind == "method" else NodeType.function
        callable_node = GraphNode(
            id=make_node_id(node_type, callable_item.qualified_name),
            type=node_type,
            name=callable_item.name,
            qualified_name=callable_item.qualified_name,
            location=callable_item.location,
            docstring=callable_item.docstring,
            metadata={"return_annotation": callable_item.return_annotation},
        )
        nodes = [callable_node]
        edges = [self._edge(parent_id, RelationshipType.contains, callable_node.id)]

        if callable_item.docstring:
            doc_node = GraphNode(
                id=make_node_id(NodeType.docstring, f"{callable_item.qualified_name}.__doc__"),
                type=NodeType.docstring,
                name="__doc__",
                qualified_name=f"{callable_item.qualified_name}.__doc__",
                docstring=callable_item.docstring,
                metadata={"text": callable_item.docstring},
            )
            nodes.append(doc_node)
            edges.append(self._edge(callable_node.id, RelationshipType.documented_by, doc_node.id))

        for parameter in callable_item.parameters:
            parameter_node = GraphNode(
                id=make_node_id(NodeType.parameter, parameter.qualified_name),
                type=NodeType.parameter,
                name=parameter.name,
                qualified_name=parameter.qualified_name,
                location=parameter.location,
                metadata={"annotation": parameter.annotation, "default": parameter.default},
            )
            nodes.append(parameter_node)
            edges.append(self._edge(callable_node.id, RelationshipType.has_parameter, parameter_node.id))

        decorator_nodes, decorator_edges = self._decorator_documents(callable_node.id, callable_item.decorators)
        nodes.extend(decorator_nodes)
        edges.extend(decorator_edges)

        return nodes, edges

    def _decorator_documents(self, parent_id: str, decorators) -> tuple[list[GraphNode], list[GraphEdge]]:
        nodes: list[GraphNode] = []
        edges: list[GraphEdge] = []
        for decorator in decorators:
            decorator_node = GraphNode(
                id=make_node_id(NodeType.decorator, decorator.qualified_name),
                type=NodeType.decorator,
                name=decorator.name,
                qualified_name=decorator.qualified_name,
                location=decorator.location,
            )
            nodes.append(decorator_node)
            edges.append(self._edge(parent_id, RelationshipType.decorated_by, decorator_node.id))
            edges.append(self._edge(parent_id, RelationshipType.depends_on, decorator_node.id))
        return nodes, edges

    def _edge(self, source: str, relationship_type: RelationshipType, target: str) -> GraphEdge:
        return GraphEdge(
            id=make_edge_id(source, relationship_type, target),
            source=source,
            target=target,
            type=relationship_type,
        )

    def _dedupe_edges(self, edges: list[GraphEdge]) -> list[GraphEdge]:
        deduped: dict[str, GraphEdge] = {}
        for edge in edges:
            deduped[edge.id] = edge
        return list(deduped.values())

    def _iter_methods(self, classes: list[ClassExtraction]) -> Iterable[CallableExtraction]:
        for class_item in classes:
            yield from class_item.methods
