"""Repository code analysis and pattern detection."""

from __future__ import annotations

from pathlib import Path

from talent_assignment.indexing.ast_parser import PythonASTParser
from talent_assignment.indexing.models import CallableExtraction, ClassExtraction, ModuleExtraction
from talent_assignment.knowledge.store import GraphStore
from talent_assignment.shared.exceptions import GraphQueryError
from talent_assignment.shared.models import CodeSnippet, GraphNode, NodeType, PatternMatch


class RepositoryCodeAnalyzer:
    """Performs code-centric analysis using the indexed graph and source files."""

    def __init__(self, graph_store: GraphStore, parser: PythonASTParser | None = None) -> None:
        self.graph_store = graph_store
        self.parser = parser or PythonASTParser()

    async def analyze_function(self, entity_name: str) -> dict:
        node = await self._resolve_entity(entity_name, {NodeType.function.value, NodeType.method.value})
        module = self._parse_node_module(node)

        callable_item = self._find_callable(module, node.qualified_name)
        if callable_item is None:
            raise GraphQueryError(f"Function or method not found in source: {entity_name}")

        return {
            "entity": node.qualified_name,
            "type": node.type.value,
            "parameters": [parameter.model_dump(mode="json") for parameter in callable_item.parameters],
            "decorators": [decorator.qualified_name for decorator in callable_item.decorators],
            "calls": callable_item.calls,
            "docstring": callable_item.docstring,
            "summary": self._summarize_callable(callable_item),
            "location": node.location.model_dump(mode="json") if node.location else None,
        }

    async def analyze_class(self, entity_name: str) -> dict:
        node = await self._resolve_entity(entity_name, {NodeType.class_.value})
        module = self._parse_node_module(node)
        class_item = next((candidate for candidate in module.classes if candidate.qualified_name == node.qualified_name), None)
        if class_item is None:
            raise GraphQueryError(f"Class not found in source: {entity_name}")
        return {
            "entity": node.qualified_name,
            "bases": class_item.bases,
            "decorators": [decorator.qualified_name for decorator in class_item.decorators],
            "methods": [method.qualified_name for method in class_item.methods],
            "docstring": class_item.docstring,
            "summary": self._summarize_class(class_item),
            "location": node.location.model_dump(mode="json") if node.location else None,
        }

    async def find_patterns(self, entity_name: str | None = None) -> list[PatternMatch]:
        modules = await self._modules_to_scan(entity_name)
        matches: list[PatternMatch] = []
        for module in modules:
            for function in module.functions:
                matches.extend(self._callable_patterns(function))
            for class_item in module.classes:
                matches.extend(self._class_patterns(class_item))
                for method in class_item.methods:
                    matches.extend(self._callable_patterns(method))
        return matches

    async def get_code_snippet(self, entity_name: str, context_lines: int = 3) -> CodeSnippet:
        node = await self._resolve_entity(entity_name)
        if node.location is None or node.location.line_start is None:
            raise GraphQueryError(f"No source location recorded for entity: {entity_name}")

        lines = Path(node.location.file_path).read_text(encoding="utf-8").splitlines()
        start = max(node.location.line_start - 1 - context_lines, 0)
        end_line = node.location.line_end or node.location.line_start
        end = min(end_line + context_lines, len(lines))
        return CodeSnippet(
            entity=node.qualified_name,
            code="\n".join(lines[start:end]),
            location=node.location,
        )

    async def explain_implementation(self, entity_name: str) -> str:
        node = await self._resolve_entity(entity_name)
        if node.type in {NodeType.function, NodeType.method}:
            analysis = await self.analyze_function(entity_name)
            return (
                f"{analysis['entity']} is a {analysis['type'].lower()} with "
                f"{len(analysis['parameters'])} parameters, decorators "
                f"{analysis['decorators'] or ['none']}, and internal calls "
                f"{analysis['calls'] or ['none']}. {analysis['summary']}"
            )
        if node.type is NodeType.class_:
            analysis = await self.analyze_class(entity_name)
            return (
                f"{analysis['entity']} inherits from {analysis['bases'] or ['no explicit base classes']}, "
                f"defines {len(analysis['methods'])} methods, and uses decorators "
                f"{analysis['decorators'] or ['none']}. {analysis['summary']}"
            )
        return f"{node.qualified_name} is a {node.type.value} entity in the indexed repository."

    async def compare_implementations(self, first_entity: str, second_entity: str) -> dict:
        first_node = await self._resolve_entity(first_entity)
        second_node = await self._resolve_entity(second_entity)
        first_summary = await self.explain_implementation(first_node.qualified_name)
        second_summary = await self.explain_implementation(second_node.qualified_name)
        return {
            "first": first_node.qualified_name,
            "second": second_node.qualified_name,
            "same_type": first_node.type == second_node.type,
            "comparison": [
                first_summary,
                second_summary,
            ],
        }

    async def _resolve_entity(self, entity_name: str, node_types: set[str] | None = None) -> GraphNode:
        node = await self.graph_store.find_by_qualified_name(entity_name)
        if node is None:
            candidates = await self.graph_store.find_entities(entity_name, node_types=list(node_types) if node_types else None, limit=1)
            node = candidates[0] if candidates else None
        if node is None:
            raise GraphQueryError(f"Unable to resolve entity: {entity_name}")
        if node_types and node.type.value not in node_types:
            raise GraphQueryError(f"Entity {entity_name} is not one of {sorted(node_types)}")
        return node

    def _parse_node_module(self, node: GraphNode) -> ModuleExtraction:
        if node.location is None:
            raise GraphQueryError(f"Entity {node.qualified_name} has no source location")
        source = Path(node.location.file_path).read_text(encoding="utf-8")
        module_name = self._module_name_for_node(node)
        return self.parser.parse_source(source=source, file_path=node.location.file_path, module_name=module_name)

    def _find_callable(self, module: ModuleExtraction, qualified_name: str) -> CallableExtraction | None:
        for function in module.functions:
            if function.qualified_name == qualified_name:
                return function
        for class_item in module.classes:
            for method in class_item.methods:
                if method.qualified_name == qualified_name:
                    return method
        return None

    async def _modules_to_scan(self, entity_name: str | None) -> list[ModuleExtraction]:
        if entity_name is None:
            modules: dict[str, ModuleExtraction] = {}
            for node in await self.graph_store.all_nodes():
                if node.type not in {NodeType.function, NodeType.method, NodeType.class_}:
                    continue
                if node.location is None or node.location.file_path in modules:
                    continue
                file_path = node.location.file_path
                module_name = self._module_name_for_node(node)
                source = Path(file_path).read_text(encoding="utf-8")
                modules[file_path] = self.parser.parse_source(source, file_path, module_name)
            return list(modules.values())

        node = await self._resolve_entity(entity_name)
        if node.location is None:
            raise GraphQueryError(f"Entity {entity_name} has no source location")
        file_path = node.location.file_path
        source = Path(file_path).read_text(encoding="utf-8")
        return [self.parser.parse_source(source, file_path, self._module_name_for_node(node))]

    def _callable_patterns(self, callable_item: CallableExtraction) -> list[PatternMatch]:
        matches: list[PatternMatch] = []
        if callable_item.decorators:
            matches.append(
                PatternMatch(
                    pattern="Decorator",
                    entity=callable_item.qualified_name,
                    evidence=[decorator.qualified_name for decorator in callable_item.decorators],
                ),
            )
        if any(
            parameter.default and "Depends(" in parameter.default or "Depends" in (parameter.annotation or "")
            for parameter in callable_item.parameters
        ):
            matches.append(
                PatternMatch(
                    pattern="Dependency Injection",
                    entity=callable_item.qualified_name,
                    evidence=["Uses Depends-style parameter injection"],
                ),
            )
        factory_calls = [call for call in callable_item.calls if call.split(".")[-1][:1].isupper()]
        if factory_calls:
            matches.append(
                PatternMatch(
                    pattern="Factory",
                    entity=callable_item.qualified_name,
                    evidence=factory_calls,
                ),
            )
        return matches

    def _class_patterns(self, class_item: ClassExtraction) -> list[PatternMatch]:
        matches: list[PatternMatch] = []
        if class_item.decorators:
            matches.append(
                PatternMatch(
                    pattern="Decorator",
                    entity=class_item.qualified_name,
                    evidence=[decorator.qualified_name for decorator in class_item.decorators],
                ),
            )
        if class_item.bases:
            matches.append(
                PatternMatch(
                    pattern="Inheritance",
                    entity=class_item.qualified_name,
                    evidence=class_item.bases,
                ),
            )
        return matches

    def _summarize_callable(self, callable_item: CallableExtraction) -> str:
        parameter_names = [parameter.name for parameter in callable_item.parameters]
        return (
            f"It accepts parameters {parameter_names or ['none']} and calls "
            f"{callable_item.calls or ['no tracked functions']}."
        )

    def _summarize_class(self, class_item: ClassExtraction) -> str:
        return (
            f"It declares methods {[method.name for method in class_item.methods] or ['none']} and "
            f"base classes {class_item.bases or ['none']}."
        )

    def _module_name_for_node(self, node: GraphNode) -> str:
        parts = node.qualified_name.split(".")
        if node.type is NodeType.method and len(parts) >= 3:
            return ".".join(parts[:-2])
        if node.type in {NodeType.function, NodeType.class_, NodeType.import_} and len(parts) >= 2:
            return ".".join(parts[:-1])
        if node.type is NodeType.module:
            return node.qualified_name
        path = Path(node.location.file_path if node.location else node.qualified_name)
        return path.stem
