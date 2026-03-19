"""Python AST parsing utilities."""

from __future__ import annotations

import ast
from pathlib import Path

from talent_assignment.indexing.models import (
    CallableExtraction,
    ClassExtraction,
    DecoratorExtraction,
    ImportExtraction,
    ModuleExtraction,
    ParameterExtraction,
)
from talent_assignment.shared.exceptions import IndexingError
from talent_assignment.shared.models import SourceLocation


class PythonASTParser:
    """Parse Python source into a structured extraction model."""

    def parse_file(self, file_path: str, repository_path: str) -> ModuleExtraction:
        path = Path(file_path)
        try:
            source = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise IndexingError(f"Failed to read {file_path}: {exc}") from exc
        module_name = self._module_name(path=path, repository_path=Path(repository_path))
        return self.parse_source(source=source, file_path=str(path), module_name=module_name)

    def parse_source(self, source: str, file_path: str, module_name: str) -> ModuleExtraction:
        try:
            tree = ast.parse(source)
        except SyntaxError as exc:
            raise IndexingError(f"Failed to parse {file_path}: {exc}") from exc

        imports: list[ImportExtraction] = []
        classes: list[ClassExtraction] = []
        functions: list[CallableExtraction] = []

        for node in tree.body:
            if isinstance(node, ast.Import):
                imports.extend(self._extract_imports(node=node, file_path=file_path, module_name=module_name))
            elif isinstance(node, ast.ImportFrom):
                imports.extend(
                    self._extract_from_imports(node=node, file_path=file_path, module_name=module_name),
                )
            elif isinstance(node, ast.ClassDef):
                classes.append(self._extract_class(node=node, file_path=file_path, module_name=module_name))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append(
                    self._extract_callable(
                        node=node,
                        file_path=file_path,
                        qualified_name=f"{module_name}.{node.name}",
                        kind="function",
                    ),
                )

        return ModuleExtraction(
            module_name=module_name,
            file_path=file_path,
            docstring=ast.get_docstring(tree),
            imports=imports,
            classes=classes,
            functions=functions,
            ast_dump=ast.dump(tree, indent=2),
        )

    @staticmethod
    def _module_name(path: Path, repository_path: Path) -> str:
        relative = path.relative_to(repository_path)
        parts = list(relative.parts)
        parts[-1] = parts[-1].removesuffix(".py")
        if parts[-1] == "__init__":
            parts = parts[:-1]
        return ".".join(parts)

    def _extract_class(self, node: ast.ClassDef, file_path: str, module_name: str) -> ClassExtraction:
        qualified_name = f"{module_name}.{node.name}"
        methods = [
            self._extract_callable(
                child,
                file_path=file_path,
                qualified_name=f"{qualified_name}.{child.name}",
                kind="method",
                class_name=node.name,
            )
            for child in node.body
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        return ClassExtraction(
            name=node.name,
            qualified_name=qualified_name,
            location=self._location(file_path, node),
            docstring=ast.get_docstring(node),
            bases=[ast.unparse(base) for base in node.bases],
            decorators=self._extract_decorators(node.decorator_list, file_path),
            methods=methods,
        )

    def _extract_callable(
        self,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        file_path: str,
        qualified_name: str,
        kind: str,
        class_name: str | None = None,
    ) -> CallableExtraction:
        parameters: list[ParameterExtraction] = []
        positional_args = list(node.args.posonlyargs) + list(node.args.args)
        positional_defaults = [None] * (len(positional_args) - len(node.args.defaults)) + list(
            node.args.defaults,
        )
        keyword_args = list(node.args.kwonlyargs)
        keyword_defaults = list(node.args.kw_defaults)

        for arg_node, default in zip(positional_args, positional_defaults):
            annotation = ast.unparse(arg_node.annotation) if arg_node.annotation is not None else None
            default_value = ast.unparse(default) if default is not None else None
            parameters.append(
                ParameterExtraction(
                    name=arg_node.arg,
                    qualified_name=f"{qualified_name}.{arg_node.arg}",
                    annotation=annotation,
                    default=default_value,
                    location=self._location(file_path, arg_node),
                ),
            )

        for arg_node, default in zip(keyword_args, keyword_defaults):
            annotation = ast.unparse(arg_node.annotation) if arg_node.annotation is not None else None
            default_value = ast.unparse(default) if default is not None else None
            parameters.append(
                ParameterExtraction(
                    name=arg_node.arg,
                    qualified_name=f"{qualified_name}.{arg_node.arg}",
                    annotation=annotation,
                    default=default_value,
                    location=self._location(file_path, arg_node),
                ),
            )

        for special_arg in (node.args.vararg, node.args.kwarg):
            if special_arg is not None:
                parameters.append(
                    ParameterExtraction(
                        name=special_arg.arg,
                        qualified_name=f"{qualified_name}.{special_arg.arg}",
                        annotation=ast.unparse(special_arg.annotation)
                        if special_arg.annotation is not None
                        else None,
                        location=self._location(file_path, special_arg),
                    ),
                )

        calls = sorted(self._collect_calls(node))

        return CallableExtraction(
            kind=kind,
            name=node.name,
            qualified_name=qualified_name,
            location=self._location(file_path, node),
            docstring=ast.get_docstring(node),
            parameters=parameters,
            decorators=self._extract_decorators(node.decorator_list, file_path),
            calls=[call for call in calls if call],
            return_annotation=ast.unparse(node.returns) if node.returns is not None else None,
            class_name=class_name,
        )

    def _extract_imports(self, node: ast.Import, file_path: str, module_name: str) -> list[ImportExtraction]:
        imports: list[ImportExtraction] = []
        for alias in node.names:
            qualified_name = alias.name
            imports.append(
                ImportExtraction(
                    name=alias.name.split(".")[-1],
                    module=module_name,
                    alias=alias.asname,
                    qualified_name=qualified_name,
                    location=self._location(file_path, node),
                ),
            )
        return imports

    def _extract_from_imports(
        self,
        node: ast.ImportFrom,
        file_path: str,
        module_name: str,
    ) -> list[ImportExtraction]:
        imports: list[ImportExtraction] = []
        for alias in node.names:
            base = node.module or ""
            qualified_name = f"{base}.{alias.name}".strip(".")
            imports.append(
                ImportExtraction(
                    name=alias.name,
                    module=module_name,
                    alias=alias.asname,
                    qualified_name=qualified_name,
                    location=self._location(file_path, node),
                ),
            )
        return imports

    def _extract_decorators(
        self,
        decorator_list: list[ast.expr],
        file_path: str,
    ) -> list[DecoratorExtraction]:
        return [
            DecoratorExtraction(
                name=self._call_name(decorator) or ast.unparse(decorator),
                qualified_name=ast.unparse(decorator),
                location=self._location(file_path, decorator),
            )
            for decorator in decorator_list
        ]

    @staticmethod
    def _location(file_path: str, node: ast.AST) -> SourceLocation:
        return SourceLocation(
            file_path=file_path,
            line_start=getattr(node, "lineno", None),
            line_end=getattr(node, "end_lineno", None),
        )

    def _call_name(self, node: ast.AST) -> str | None:
        try:
            if isinstance(node, ast.Name):
                return node.id
            if isinstance(node, ast.Attribute):
                return ast.unparse(node)
            return ast.unparse(node)
        except Exception:
            return None

    def _collect_calls(self, node: ast.AST) -> set[str]:
        calls: set[str] = set()
        for child in ast.walk(node):
            if not isinstance(child, ast.Call):
                continue
            name = self._call_name(child.func)
            if name is not None:
                calls.add(name)
        return calls
