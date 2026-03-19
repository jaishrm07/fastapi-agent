"""Indexer MCP agent."""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

from talent_assignment.indexing.repository_indexer import RepositoryIndexer
from talent_assignment.mcp.server import BaseMCPAgent
from talent_assignment.shared.config import RepositorySettings
from talent_assignment.shared.models import ServiceHealth


class IndexRepositoryArgs(BaseModel):
    repository_path: str | None = None
    repository_url: str | None = None
    destination_path: str | None = None
    branch: str = "master"
    clear_existing: bool = True
    changed_files: list[str] | None = None

    @model_validator(mode="after")
    def validate_source(self) -> "IndexRepositoryArgs":
        if not self.repository_path and not self.repository_url:
            raise ValueError("Either repository_path or repository_url must be provided.")
        return self


class IndexFileArgs(BaseModel):
    file_path: str
    repository_path: str


class ParseSourceArgs(BaseModel):
    source: str


class ExtractEntitiesArgs(BaseModel):
    source: str
    module_name: str = "inline"
    file_path: str = "<inline>"


class JobArgs(BaseModel):
    job_id: str


class IndexerAgent(BaseMCPAgent):
    """Agent responsible for repository indexing and AST extraction."""

    def __init__(self, indexer: RepositoryIndexer, repository_settings: RepositorySettings) -> None:
        super().__init__(
            name="indexer",
            description="Parse Python repositories and build the shared knowledge graph.",
        )
        self.indexer = indexer
        self.repository_settings = repository_settings
        self.register_tool(
            "index_repository",
            "Perform a full or incremental repository index.",
            IndexRepositoryArgs,
            self.index_repository,
        )
        self.register_tool("index_file", "Index a single Python file.", IndexFileArgs, self.index_file)
        self.register_tool("parse_python_ast", "Parse Python source into an AST dump.", ParseSourceArgs, self.parse_python_ast)
        self.register_tool("extract_entities", "Extract entities from Python source.", ExtractEntitiesArgs, self.extract_entities)
        self.register_tool("get_index_status", "Get repository indexing job status.", JobArgs, self.get_index_status)

    async def health(self) -> ServiceHealth:
        return ServiceHealth(
            service=self.name,
            status="ok",
            details={"jobs": len(self.indexer.jobs)},
        )

    async def index_repository(self, args: IndexRepositoryArgs) -> dict:
        repository_path = args.repository_path
        if args.repository_url:
            destination_path = args.destination_path or self.repository_settings.source_path
            repository_path = await self.indexer.clone_repository(args.repository_url, destination_path, args.branch)
        assert repository_path is not None
        job = await self.indexer.index_repository(
            repository_path=repository_path,
            clear_existing=args.clear_existing,
            changed_files=args.changed_files,
        )
        return job.model_dump(mode="json")

    async def index_file(self, args: IndexFileArgs) -> dict:
        statistics = await self.indexer.index_file(args.file_path, args.repository_path)
        return statistics.model_dump(mode="json")

    async def parse_python_ast(self, args: ParseSourceArgs) -> dict:
        return {"ast_dump": self.indexer.parse_python_ast(args.source)}

    async def extract_entities(self, args: ExtractEntitiesArgs) -> dict:
        extraction = self.indexer.extract_entities(args.source, args.module_name, args.file_path)
        return extraction.model_dump(mode="json")

    async def get_index_status(self, args: JobArgs) -> dict:
        return self.indexer.get_index_status(args.job_id).model_dump(mode="json")
