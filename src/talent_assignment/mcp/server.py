"""MCP server abstraction for FastAPI services."""

from __future__ import annotations

import inspect
import logging
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError

from talent_assignment.mcp.protocol import MCPError, MCPRequest, MCPResponse, ToolDefinition
from talent_assignment.shared.exceptions import MCPProtocolError, ToolExecutionError
from talent_assignment.shared.logging import configure_logging, set_correlation_id
from talent_assignment.shared.models import ServiceHealth

logger = logging.getLogger(__name__)

ToolHandler = Callable[[BaseModel], Awaitable[Any] | Any]


@dataclass(slots=True)
class RegisteredTool:
    """Registered MCP tool metadata."""

    name: str
    description: str
    input_model: type[BaseModel]
    handler: ToolHandler

    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=self.name,
            description=self.description,
            input_schema=self.input_model.model_json_schema(),
        )


class EmptyArgs(BaseModel):
    """Default input schema for tools with no arguments."""


class BaseMCPAgent:
    """Base class for MCP-backed agents."""

    def __init__(self, name: str, version: str = "0.1.0", description: str = "") -> None:
        self.name = name
        self.version = version
        self.description = description
        self._tools: dict[str, RegisteredTool] = {}
        self.logger = logging.getLogger(f"talent_assignment.agent.{name}")

    def register_tool(
        self,
        name: str,
        description: str,
        input_model: type[BaseModel],
        handler: ToolHandler,
    ) -> None:
        self._tools[name] = RegisteredTool(
            name=name,
            description=description,
            input_model=input_model,
            handler=handler,
        )

    def list_tools(self) -> list[ToolDefinition]:
        return [tool.definition() for tool in self._tools.values()]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        tool = self._tools.get(name)
        if tool is None:
            raise MCPProtocolError(f"Unknown tool: {name}")

        try:
            parsed_args = tool.input_model.model_validate(arguments)
        except ValidationError as exc:
            raise MCPProtocolError(f"Invalid arguments for tool {name}") from exc

        try:
            result = tool.handler(parsed_args)
            if inspect.isawaitable(result):
                result = await result
            return result
        except Exception as exc:  # pragma: no cover - surfaced in tests through JSON error bodies
            self.logger.exception("Tool execution failed: %s", name)
            raise ToolExecutionError(f"{self.name}.{name} failed: {exc}") from exc

    async def health(self) -> ServiceHealth:
        return ServiceHealth(service=self.name, status="ok")


def _response(
    request_id: int | str | None,
    result: Any | None = None,
    error: MCPError | None = None,
) -> JSONResponse:
    payload = MCPResponse(id=request_id, result=result, error=error)
    status_code = 200 if error is None else 400
    return JSONResponse(status_code=status_code, content=payload.model_dump(mode="json"))


def create_mcp_app(agent: BaseMCPAgent, log_level: str = "INFO") -> FastAPI:
    """Build a FastAPI application exposing a JSON-RPC MCP endpoint."""

    configure_logging(log_level)
    app = FastAPI(title=f"{agent.name} MCP Server", version=agent.version)

    @app.middleware("http")
    async def correlation_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
        correlation_id = set_correlation_id(request.headers.get("x-correlation-id"))
        response = await call_next(request)
        response.headers["x-correlation-id"] = correlation_id
        return response

    @app.exception_handler(MCPProtocolError)
    async def handle_protocol_error(_: Request, exc: MCPProtocolError) -> JSONResponse:
        return _response(
            request_id=None,
            error=MCPError(code=-32602, message=str(exc)),
        )

    @app.exception_handler(ToolExecutionError)
    async def handle_tool_error(_: Request, exc: ToolExecutionError) -> JSONResponse:
        return _response(
            request_id=None,
            error=MCPError(code=-32000, message=str(exc)),
        )

    @app.post("/mcp")
    async def mcp_endpoint(payload: MCPRequest) -> JSONResponse:
        logger.debug("Handling MCP request %s for %s", payload.method, agent.name)

        if payload.method == "initialize":
            return _response(
                payload.id,
                {
                    "name": agent.name,
                    "version": agent.version,
                    "description": agent.description,
                },
            )

        if payload.method == "tools/list":
            return _response(
                payload.id,
                {"tools": [tool.model_dump(mode="json") for tool in agent.list_tools()]},
            )

        if payload.method == "tools/call":
            tool_name = payload.params.get("name")
            arguments = payload.params.get("arguments", {})
            if not isinstance(tool_name, str):
                raise MCPProtocolError("tools/call requires a string 'name'")
            if not isinstance(arguments, dict):
                raise MCPProtocolError("tools/call requires an object 'arguments'")

            result = await agent.call_tool(tool_name, arguments)
            if isinstance(result, BaseModel):
                result = result.model_dump(mode="json")
            return _response(payload.id, {"content": result})

        return _response(
            payload.id,
            error=MCPError(code=-32601, message=f"Unsupported method: {payload.method}"),
        )

    @app.get("/health")
    async def health() -> ServiceHealth:
        return await agent.health()

    return app
