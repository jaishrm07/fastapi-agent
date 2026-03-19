from __future__ import annotations

from pathlib import Path

import pytest

from talent_assignment.analysis.code_analysis import RepositoryCodeAnalyzer
from talent_assignment.indexing.ast_parser import PythonASTParser
from talent_assignment.indexing.repository_indexer import RepositoryIndexer
from talent_assignment.knowledge.in_memory import InMemoryGraphStore


@pytest.mark.asyncio
async def test_repository_indexer_populates_graph(repo_path: Path):
    store = InMemoryGraphStore()
    indexer = RepositoryIndexer(store, PythonASTParser())

    job = await indexer.index_repository(str(repo_path))

    assert job.status.value == "completed"
    assert job.files_processed == 3
    statistics = await store.get_statistics()
    assert statistics.total_nodes > 0
    assert statistics.nodes_by_type["Function"] >= 2
    assert statistics.edges_by_type["CONTAINS"] >= 3

    create_app = await store.find_by_qualified_name("app.main.create_app")
    assert create_app is not None
    dependencies = await store.get_dependencies(create_app.id)
    dependency_names = {node.qualified_name for node in dependencies}
    assert "app.routing.APIRouter" in dependency_names
    assert "app.main.FastAPI" in dependency_names


def test_parser_extracts_classes_and_functions(repo_path: Path):
    parser = PythonASTParser()
    module = parser.parse_file(str(repo_path / "app" / "main.py"), str(repo_path))

    assert module.module_name == "app.main"
    assert {item.name for item in module.classes} == {"FastAPI", "AppFactory"}
    assert {item.name for item in module.functions} == {"create_app"}
    create_app = module.functions[0]
    assert any(parameter.default == "Depends(UserService)" for parameter in create_app.parameters)


@pytest.mark.asyncio
async def test_code_analyzer_detects_patterns(repo_path: Path):
    store = InMemoryGraphStore()
    indexer = RepositoryIndexer(store, PythonASTParser())
    await indexer.index_repository(str(repo_path))
    analyzer = RepositoryCodeAnalyzer(store, PythonASTParser())

    function_analysis = await analyzer.analyze_function("app.main.create_app")
    assert function_analysis["entity"] == "app.main.create_app"
    assert "APIRouter" in function_analysis["summary"]

    patterns = await analyzer.find_patterns()
    pattern_index = {(match.pattern, match.entity) for match in patterns}
    assert ("Dependency Injection", "app.main.create_app") in pattern_index
    assert ("Decorator", "app.routing.list_users") in pattern_index
    assert ("Inheritance", "app.services.UserService") in pattern_index
