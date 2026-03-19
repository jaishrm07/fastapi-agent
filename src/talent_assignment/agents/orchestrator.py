"""Orchestrator MCP agent."""

from __future__ import annotations

import asyncio
import re
from hashlib import sha1
from typing import Any

from pydantic import BaseModel, Field

from talent_assignment.mcp.client import ServiceRegistry
from talent_assignment.mcp.server import BaseMCPAgent
from talent_assignment.shared.config import AppSettings
from talent_assignment.shared.logging import get_correlation_id
from talent_assignment.shared.models import (
    AgentExecutionResult,
    QueryAnalysis,
    RoutingDecision,
    ServiceHealth,
)

_STOPWORDS = {
    "what",
    "how",
    "does",
    "explain",
    "compare",
    "show",
    "me",
    "the",
    "for",
    "and",
    "with",
    "from",
    "that",
    "this",
    "used",
    "all",
    "find",
    "used",
    "why",
    "are",
}


class AnalyzeQueryArgs(BaseModel):
    query: str


class RouteArgs(BaseModel):
    analysis: QueryAnalysis


class ConversationArgs(BaseModel):
    session_id: str
    limit: int = 8


class SynthesisArgs(BaseModel):
    query: str
    analysis: QueryAnalysis
    routing: RoutingDecision
    agent_outputs: list[AgentExecutionResult] = Field(default_factory=list)
    context_summary: str | None = None


class HandleQueryArgs(BaseModel):
    session_id: str
    message: str
    repository_path: str | None = None


class OrchestratorAgent(BaseMCPAgent):
    """Coordinates agent execution and synthesizes final answers."""

    def __init__(self, registry: ServiceRegistry, settings: AppSettings) -> None:
        super().__init__(
            name="orchestrator",
            description="Analyze queries, route them to specialized agents, and synthesize answers.",
        )
        self.registry = registry
        self.settings = settings
        self.register_tool("analyze_query", "Classify query intent and extract entities.", AnalyzeQueryArgs, self.analyze_query)
        self.register_tool("route_to_agents", "Choose the agents needed for a query.", RouteArgs, self.route_to_agents)
        self.register_tool("get_conversation_context", "Fetch recent conversation history.", ConversationArgs, self.get_conversation_context)
        self.register_tool("synthesize_response", "Combine agent outputs into a coherent answer.", SynthesisArgs, self.synthesize_response)
        self.register_tool("handle_query", "End-to-end query handling for the gateway.", HandleQueryArgs, self.handle_query)

    async def health(self) -> ServiceHealth:
        downstream = await self.registry.health_all()
        status = "ok" if all(item["status"] == "ok" for item in downstream.values()) else "degraded"
        return ServiceHealth(service=self.name, status=status, details=downstream)

    async def analyze_query(self, args: AnalyzeQueryArgs) -> QueryAnalysis:
        query = args.query.strip()
        lowered = query.lower()
        entities = self._extract_entities(query)
        intents: list[str] = []

        if any(keyword in lowered for keyword in ("index", "re-index", "reindex", "ingest", "scan repository")):
            intents.append("index")
        if any(keyword in lowered for keyword in ("dependency", "depends", "dependents", "imports", "inherit", "related")):
            intents.append("graph")
        if any(keyword in lowered for keyword in ("docstring", "snippet", "implementation", "explain", "compare", "pattern", "show me")):
            intents.append("analysis")
        if not intents:
            intents = ["lookup"]

        return QueryAnalysis(
            query=query,
            normalized_query=lowered,
            intents=intents,
            entities=entities,
            needs_graph_reasoning="graph" in intents or any(
                keyword in lowered for keyword in ("what classes", "find all", "lifecycle")
            ),
            needs_code_snippet=any(keyword in lowered for keyword in ("snippet", "show me", "docstring")),
            should_index="index" in intents,
        )

    async def route_to_agents(self, args: RouteArgs) -> RoutingDecision:
        analysis = args.analysis
        agents: list[str] = []
        reasons: dict[str, str] = {}

        if analysis.should_index:
            agents.append("indexer")
            reasons["indexer"] = "The query asks for repository indexing or refresh."
        if analysis.needs_graph_reasoning or any(intent in analysis.intents for intent in ("graph", "lookup")):
            agents.append("graph_query")
            reasons["graph_query"] = "The query requires entity lookup or relationship traversal."
        if analysis.needs_code_snippet or "analysis" in analysis.intents or any(
            token in analysis.normalized_query for token in ("how does", "explain", "compare", "pattern")
        ):
            agents.append("code_analyst")
            reasons["code_analyst"] = "The query requires source-level explanation or pattern detection."

        if not agents:
            agents.append("graph_query")
            reasons["graph_query"] = "Fallback entity lookup."

        execution_mode = "parallel" if len(agents) > 1 and "indexer" not in agents else "sequential"
        return RoutingDecision(agents=agents, execution_mode=execution_mode, reasons=reasons)

    async def get_conversation_context(self, args: ConversationArgs) -> dict:
        return await self.registry.get("memory").call_tool(
            "get_session_context",
            {"session_id": args.session_id, "limit": args.limit},
        )

    async def synthesize_response(self, args: SynthesisArgs) -> dict:
        lines = [f"Query: {args.query}"]
        if args.context_summary:
            lines.append(f"Context: {args.context_summary}")

        successful_results = [result for result in args.agent_outputs if result.success]
        failed_results = [result for result in args.agent_outputs if not result.success]

        if not successful_results:
            lines.append("No specialized agent produced a successful result.")
        else:
            for result in successful_results:
                lines.append(self._summarize_agent_result(result))

        if failed_results:
            lines.append(
                "Errors: " + "; ".join(f"{result.agent}.{result.tool}: {result.error}" for result in failed_results),
            )

        answer = "\n".join(lines)
        return {"response": answer, "analysis": args.analysis.model_dump(mode="json"), "routing": args.routing.model_dump(mode="json")}

    async def handle_query(self, args: HandleQueryArgs) -> dict:
        cache_key = sha1(args.message.strip().lower().encode("utf-8")).hexdigest()
        cached = await self.registry.get("memory").call_tool(
            "get_cached_response",
            {"session_id": args.session_id, "cache_key": cache_key},
        )
        if cached.get("payload"):
            return {**cached["payload"], "cached": True}

        context = await self.get_conversation_context(
            ConversationArgs(session_id=args.session_id, limit=self.settings.default_session_window),
        )
        analysis = await self.analyze_query(AnalyzeQueryArgs(query=args.message))
        routing = await self.route_to_agents(RouteArgs(analysis=analysis))

        agent_outputs = await self._execute_plan(
            message=args.message,
            analysis=analysis,
            routing=routing,
            repository_path=args.repository_path,
        )

        context_summary = self._context_summary(context)
        synthesis = await self.synthesize_response(
            SynthesisArgs(
                query=args.message,
                analysis=analysis,
                routing=routing,
                agent_outputs=agent_outputs,
                context_summary=context_summary,
            ),
        )

        correlation_id = get_correlation_id()
        await self.registry.get("memory").call_tool(
            "append_message",
            {
                "session_id": args.session_id,
                "role": "user",
                "content": args.message,
                "correlation_id": correlation_id,
            },
        )
        await self.registry.get("memory").call_tool(
            "append_message",
            {
                "session_id": args.session_id,
                "role": "assistant",
                "content": synthesis["response"],
                "correlation_id": correlation_id,
                "metadata": {"analysis": analysis.model_dump(mode="json"), "routing": routing.model_dump(mode="json")},
            },
        )

        payload = {
            "cached": False,
            "response": synthesis["response"],
            "analysis": analysis.model_dump(mode="json"),
            "routing": routing.model_dump(mode="json"),
            "agent_outputs": [result.model_dump(mode="json") for result in agent_outputs],
        }
        await self.registry.get("memory").call_tool(
            "cache_response",
            {"session_id": args.session_id, "cache_key": cache_key, "payload": payload},
        )
        return payload

    async def _execute_plan(
        self,
        message: str,
        analysis: QueryAnalysis,
        routing: RoutingDecision,
        repository_path: str | None,
    ) -> list[AgentExecutionResult]:
        tasks = [self._execute_agent(agent, message, analysis, repository_path) for agent in routing.agents]
        if routing.execution_mode == "parallel":
            return list(await asyncio.gather(*tasks))
        results: list[AgentExecutionResult] = []
        for task in tasks:
            results.append(await task)
        return results

    async def _execute_agent(
        self,
        agent_name: str,
        message: str,
        analysis: QueryAnalysis,
        repository_path: str | None,
    ) -> AgentExecutionResult:
        try:
            if agent_name == "indexer":
                payload = await self.registry.get("indexer").call_tool(
                    "index_repository",
                    {
                        "repository_path": repository_path or self.settings.repository.source_path,
                        "clear_existing": True,
                    },
                )
                return AgentExecutionResult(agent=agent_name, tool="index_repository", success=True, payload=payload)
            if agent_name == "graph_query":
                tool_name, arguments = self._graph_tool_for(message, analysis)
                payload = await self.registry.get("graph_query").call_tool(tool_name, arguments)
                return AgentExecutionResult(agent=agent_name, tool=tool_name, success=True, payload=payload)
            if agent_name == "code_analyst":
                tool_name, arguments = self._analysis_tool_for(message, analysis)
                payload = await self.registry.get("code_analyst").call_tool(tool_name, arguments)
                return AgentExecutionResult(agent=agent_name, tool=tool_name, success=True, payload=payload)
            raise ValueError(f"Unsupported agent in plan: {agent_name}")
        except Exception as exc:
            return AgentExecutionResult(agent=agent_name, tool="dispatch", success=False, error=str(exc))

    def _graph_tool_for(self, message: str, analysis: QueryAnalysis) -> tuple[str, dict[str, Any]]:
        lowered = message.lower()
        entity = analysis.entities[0] if analysis.entities else message
        if "dependents" in lowered or "what depends" in lowered:
            return "get_dependents", {"entity_name": entity}
        if "dependency" in lowered or "depends on" in lowered:
            return "get_dependencies", {"entity_name": entity}
        if "import" in lowered:
            return "trace_imports", {"entity_name": entity}
        if "related" in lowered:
            return "find_related", {"entity_name": entity, "relationship_type": "DEPENDS_ON"}
        if "statistics" in lowered:
            return "get_statistics", {}
        return "find_entity", {"name": entity, "limit": 10}

    def _analysis_tool_for(self, message: str, analysis: QueryAnalysis) -> tuple[str, dict[str, Any]]:
        lowered = message.lower()
        entities = analysis.entities
        entity = entities[0] if entities else message
        if "compare" in lowered and len(entities) >= 2:
            return "compare_implementations", {"first_entity": entities[0], "second_entity": entities[1]}
        if "pattern" in lowered or "design" in lowered or "decorator" in lowered:
            return "find_patterns", {"entity_name": entity if entities else None}
        if "snippet" in lowered or "show me" in lowered:
            return "get_code_snippet", {"entity_name": entity, "context_lines": 3}
        if "class" in lowered and "what classes" not in lowered:
            return "analyze_class", {"entity_name": entity}
        if any(token in lowered for token in ("function", "method", "docstring")):
            return "analyze_function", {"entity_name": entity}
        return "explain_implementation", {"entity_name": entity}

    def _extract_entities(self, query: str) -> list[str]:
        quoted = re.findall(r'"([^"]+)"', query)
        if quoted:
            return quoted
        tokens = re.findall(r"\b[A-Za-z_][A-Za-z0-9_\.]*\b", query)
        entities: list[str] = []
        for token in tokens:
            if token.lower() in _STOPWORDS or len(token) < 3:
                continue
            if "." in token or token[:1].isupper():
                entities.append(token)
        entities.sort(key=lambda token: (0 if "." in token else 1, token.lower()))
        return entities[:5]

    def _context_summary(self, context: dict) -> str | None:
        messages = context.get("messages", [])
        if not messages:
            return None
        latest = messages[-2:]
        summary_parts = [f"{message['role']}: {message['content'][:80]}" for message in latest]
        return " | ".join(summary_parts)

    def _summarize_agent_result(self, result: AgentExecutionResult) -> str:
        if result.agent == "graph_query":
            if "matches" in result.payload:
                matches = [match["qualified_name"] for match in result.payload["matches"]]
                return f"Graph lookup found: {matches or ['no matches']}."
            if "dependencies" in result.payload:
                matches = [match["qualified_name"] for match in result.payload["dependencies"]]
                return f"Dependencies for {result.payload['entity']}: {matches or ['none']}."
            if "dependents" in result.payload:
                matches = [match["qualified_name"] for match in result.payload["dependents"]]
                return f"Dependents for {result.payload['entity']}: {matches or ['none']}."
            if "trace" in result.payload:
                return f"Import trace for {result.payload['entity']}: {result.payload['trace'] or ['no import chain']}."
            if "rows" in result.payload:
                return f"Custom graph query returned {len(result.payload['rows'])} rows."
        if result.agent == "code_analyst":
            if "explanation" in result.payload:
                return result.payload["explanation"]
            if "matches" in result.payload:
                patterns = [match["pattern"] for match in result.payload["matches"]]
                return f"Pattern analysis found: {patterns or ['no obvious patterns']}."
            if "code" in result.payload:
                return f"Code snippet for {result.payload['entity']}:\n{result.payload['code']}"
            return f"Code analysis: {result.payload}"
        if result.agent == "indexer":
            return (
                f"Repository indexing completed with status {result.payload['status']} "
                f"across {result.payload['files_processed']} files."
            )
        return f"{result.agent} returned {result.payload}"
