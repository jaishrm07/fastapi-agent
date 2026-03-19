"""JSON-RPC flavoured MCP protocol models."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from talent_assignment.shared.models import JsonDict


class MCPError(BaseModel):
    """JSON-RPC error object."""

    code: int
    message: str
    data: JsonDict = Field(default_factory=dict)


class MCPRequest(BaseModel):
    """JSON-RPC request envelope."""

    jsonrpc: str = "2.0"
    id: int | str | None = None
    method: str
    params: JsonDict = Field(default_factory=dict)


class MCPResponse(BaseModel):
    """JSON-RPC response envelope."""

    jsonrpc: str = "2.0"
    id: int | str | None = None
    result: Any | None = None
    error: MCPError | None = None


class ToolDefinition(BaseModel):
    """Description of an MCP tool."""

    name: str
    description: str
    input_schema: JsonDict
