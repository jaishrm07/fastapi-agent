"""MCP client helpers for HTTP and in-process agent calls."""

from __future__ import annotations

import abc
from typing import Any

import httpx
from fastapi import FastAPI

from talent_assignment.mcp.protocol import MCPRequest
from talent_assignment.shared.exceptions import MCPProtocolError
from talent_assignment.shared.models import JsonDict


class MCPClient(abc.ABC):
    """Abstract client for invoking MCP tools."""

    @abc.abstractmethod
    async def call_tool(self, name: str, arguments: JsonDict | None = None) -> JsonDict:
        raise NotImplementedError

    @abc.abstractmethod
    async def list_tools(self) -> list[JsonDict]:
        raise NotImplementedError

    @abc.abstractmethod
    async def health(self) -> JsonDict:
        raise NotImplementedError

    async def close(self) -> None:
        return None


class HTTPMCPClient(MCPClient):
    """HTTP transport for MCP requests."""

    def __init__(self, base_url: str, timeout_seconds: float = 15.0) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=timeout_seconds)
        self._request_id = 0

    async def _post(self, method: str, params: JsonDict | None = None) -> JsonDict:
        self._request_id += 1
        response = await self._client.post(
            "/mcp",
            json=MCPRequest(id=self._request_id, method=method, params=params or {}).model_dump(
                mode="json",
            ),
        )
        payload = response.json()
        if payload.get("error"):
            message = payload["error"].get("message", "Unknown MCP error")
            raise MCPProtocolError(message)
        response.raise_for_status()
        return payload["result"]

    async def call_tool(self, name: str, arguments: JsonDict | None = None) -> JsonDict:
        result = await self._post("tools/call", {"name": name, "arguments": arguments or {}})
        return result["content"]

    async def list_tools(self) -> list[JsonDict]:
        result = await self._post("tools/list")
        return result["tools"]

    async def health(self) -> JsonDict:
        response = await self._client.get("/health")
        response.raise_for_status()
        return response.json()

    async def close(self) -> None:
        await self._client.aclose()


class InProcessMCPClient(HTTPMCPClient):
    """In-process client backed by an ASGI transport."""

    def __init__(self, app: FastAPI, base_url: str = "http://testserver", timeout_seconds: float = 15.0):
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=timeout_seconds,
            transport=httpx.ASGITransport(app=app),
        )
        self._request_id = 0


class ServiceRegistry:
    """Lookup table for MCP clients keyed by service name."""

    def __init__(self, clients: dict[str, MCPClient]) -> None:
        self._clients = clients

    def get(self, service_name: str) -> MCPClient:
        try:
            return self._clients[service_name]
        except KeyError as exc:
            raise MCPProtocolError(f"Unknown service: {service_name}") from exc

    async def health_all(self) -> dict[str, JsonDict]:
        return {
            service_name: await client.health()
            for service_name, client in self._clients.items()
        }

    async def close(self) -> None:
        for client in self._clients.values():
            await client.close()
