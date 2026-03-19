"""Typed domain models shared across the system."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field


JsonDict = dict[str, Any]


class NodeType(str, Enum):
    """Supported graph node types."""

    module = "Module"
    class_ = "Class"
    function = "Function"
    method = "Method"
    parameter = "Parameter"
    decorator = "Decorator"
    import_ = "Import"
    docstring = "Docstring"
    file = "File"


class RelationshipType(str, Enum):
    """Supported graph edge types."""

    contains = "CONTAINS"
    imports = "IMPORTS"
    inherits_from = "INHERITS_FROM"
    calls = "CALLS"
    decorated_by = "DECORATED_BY"
    has_parameter = "HAS_PARAMETER"
    documented_by = "DOCUMENTED_BY"
    depends_on = "DEPENDS_ON"


class MessageRole(str, Enum):
    """Conversation participant roles."""

    user = "user"
    assistant = "assistant"
    system = "system"


class SourceLocation(BaseModel):
    """File location for a code entity."""

    file_path: str
    line_start: int | None = None
    line_end: int | None = None


class GraphNode(BaseModel):
    """A node in the shared knowledge graph."""

    id: str
    type: NodeType
    name: str
    qualified_name: str
    location: SourceLocation | None = None
    docstring: str | None = None
    metadata: JsonDict = Field(default_factory=dict)


class GraphEdge(BaseModel):
    """A relationship between graph nodes."""

    id: str
    source: str
    target: str
    type: RelationshipType
    metadata: JsonDict = Field(default_factory=dict)


class GraphStatistics(BaseModel):
    """Aggregate graph statistics."""

    total_nodes: int = 0
    total_edges: int = 0
    nodes_by_type: dict[str, int] = Field(default_factory=dict)
    edges_by_type: dict[str, int] = Field(default_factory=dict)


class ConversationMessage(BaseModel):
    """A single message in session history."""

    session_id: str
    role: MessageRole
    content: str
    correlation_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: JsonDict = Field(default_factory=dict)


class ConversationContext(BaseModel):
    """Conversation history and cached metadata for a session."""

    session_id: str
    messages: list[ConversationMessage] = Field(default_factory=list)
    cached_responses: dict[str, JsonDict] = Field(default_factory=dict)
    preferences: JsonDict = Field(default_factory=dict)


class QueryAnalysis(BaseModel):
    """Structured intent analysis for a user query."""

    query: str
    normalized_query: str
    intents: list[str] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list)
    needs_graph_reasoning: bool = False
    needs_code_snippet: bool = False
    should_index: bool = False


class RoutingDecision(BaseModel):
    """Chosen agent execution plan."""

    agents: list[str]
    execution_mode: Literal["parallel", "sequential"] = "parallel"
    reasons: dict[str, str] = Field(default_factory=dict)


class AgentExecutionResult(BaseModel):
    """Output from an individual agent tool invocation."""

    agent: str
    tool: str
    success: bool
    payload: JsonDict = Field(default_factory=dict)
    error: str | None = None


class IndexJobStatus(str, Enum):
    """Lifecycle states for indexing jobs."""

    pending = "pending"
    running = "running"
    completed = "completed"
    failed = "failed"


class IndexJob(BaseModel):
    """Repository indexing job state."""

    job_id: str = Field(default_factory=lambda: str(uuid4()))
    status: IndexJobStatus = IndexJobStatus.pending
    repository_path: str
    started_at: datetime | None = None
    finished_at: datetime | None = None
    total_files: int = 0
    files_processed: int = 0
    errors: list[str] = Field(default_factory=list)
    statistics: GraphStatistics | None = None


class ServiceHealth(BaseModel):
    """Health response for a service."""

    service: str
    status: Literal["ok", "degraded", "error"]
    details: JsonDict = Field(default_factory=dict)


class PatternMatch(BaseModel):
    """Heuristic pattern match discovered in code."""

    pattern: str
    entity: str
    evidence: list[str] = Field(default_factory=list)


class CodeSnippet(BaseModel):
    """Code snippet with source location metadata."""

    entity: str
    code: str
    location: SourceLocation | None = None
