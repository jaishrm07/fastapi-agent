"""Code analyst MCP agent."""

from __future__ import annotations

from pydantic import BaseModel, Field

from talent_assignment.analysis.code_analysis import RepositoryCodeAnalyzer
from talent_assignment.mcp.server import BaseMCPAgent
from talent_assignment.shared.models import PatternMatch, ServiceHealth


class EntityArgs(BaseModel):
    entity_name: str


class PatternArgs(BaseModel):
    entity_name: str | None = None


class CodeSnippetArgs(BaseModel):
    entity_name: str
    context_lines: int = 3


class CompareArgs(BaseModel):
    first_entity: str
    second_entity: str


class CodeAnalystAgent(BaseMCPAgent):
    """Agent that explains and compares code implementations."""

    def __init__(self, analyzer: RepositoryCodeAnalyzer) -> None:
        super().__init__(
            name="code_analyst",
            description="Explain repository code and detect implementation patterns.",
        )
        self.analyzer = analyzer
        self.register_tool("analyze_function", "Analyze a function or method implementation.", EntityArgs, self.analyze_function)
        self.register_tool("analyze_class", "Analyze a class implementation.", EntityArgs, self.analyze_class)
        self.register_tool("find_patterns", "Detect patterns in source code.", PatternArgs, self.find_patterns)
        self.register_tool("get_code_snippet", "Extract source code with context lines.", CodeSnippetArgs, self.get_code_snippet)
        self.register_tool("explain_implementation", "Explain how a code entity works.", EntityArgs, self.explain_implementation)
        self.register_tool("compare_implementations", "Compare two code entities.", CompareArgs, self.compare_implementations)

    async def health(self) -> ServiceHealth:
        return ServiceHealth(service=self.name, status="ok")

    async def analyze_function(self, args: EntityArgs) -> dict:
        return await self.analyzer.analyze_function(args.entity_name)

    async def analyze_class(self, args: EntityArgs) -> dict:
        return await self.analyzer.analyze_class(args.entity_name)

    async def find_patterns(self, args: PatternArgs) -> dict:
        matches = await self.analyzer.find_patterns(args.entity_name)
        return {"matches": [match.model_dump(mode="json") for match in matches]}

    async def get_code_snippet(self, args: CodeSnippetArgs) -> dict:
        return (await self.analyzer.get_code_snippet(args.entity_name, args.context_lines)).model_dump(
            mode="json",
        )

    async def explain_implementation(self, args: EntityArgs) -> dict:
        return {"explanation": await self.analyzer.explain_implementation(args.entity_name)}

    async def compare_implementations(self, args: CompareArgs) -> dict:
        return await self.analyzer.compare_implementations(args.first_entity, args.second_entity)
