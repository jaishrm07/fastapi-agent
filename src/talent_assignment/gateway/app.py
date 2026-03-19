"""External FastAPI gateway."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterable

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse

from talent_assignment.gateway.models import ChatRequest, ChatResponse, IndexRequest
from talent_assignment.mcp.client import ServiceRegistry
from talent_assignment.shared.config import AppSettings
from talent_assignment.shared.logging import configure_logging, set_correlation_id


def create_gateway_app(registry: ServiceRegistry, settings: AppSettings) -> FastAPI:
    """Build the external API gateway."""

    configure_logging(settings.log_level)
    app = FastAPI(title="FastAPI Repository Chat Gateway", version="0.1.0")

    @app.middleware("http")
    async def correlation_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
        correlation_id = set_correlation_id(request.headers.get("x-correlation-id"))
        response = await call_next(request)
        response.headers["x-correlation-id"] = correlation_id
        return response

    @app.post("/api/chat", response_model=ChatResponse)
    async def chat(request: ChatRequest):
        payload = await registry.get("orchestrator").call_tool(
            "handle_query",
            {
                "session_id": request.session_id,
                "message": request.message,
                "repository_path": request.repository_path,
            },
        )
        if request.stream:
            return StreamingResponse(
                _stream_payload(payload),
                media_type="application/x-ndjson",
            )
        return ChatResponse(session_id=request.session_id, **payload)

    @app.post("/api/index")
    async def index_repository(request: IndexRequest):
        payload = await registry.get("indexer").call_tool(
            "index_repository",
            request.model_dump(mode="json"),
        )
        return payload

    @app.get("/api/index/status/{job_id}")
    async def index_status(job_id: str):
        return await registry.get("indexer").call_tool("get_index_status", {"job_id": job_id})

    @app.get("/api/agents/health")
    async def agent_health():
        downstream = await registry.health_all()
        downstream["gateway"] = {"service": "gateway", "status": "ok"}
        return downstream

    @app.get("/api/graph/statistics")
    async def graph_statistics():
        return await registry.get("graph_query").call_tool("get_statistics", {})

    @app.get("/health")
    async def health():
        return {"service": "gateway", "status": "ok"}

    @app.websocket("/ws/chat")
    async def websocket_chat(websocket: WebSocket) -> None:
        await websocket.accept()
        try:
            while True:
                message = ChatRequest.model_validate(await websocket.receive_json())
                payload = await registry.get("orchestrator").call_tool(
                    "handle_query",
                    {
                        "session_id": message.session_id,
                        "message": message.message,
                        "repository_path": message.repository_path,
                    },
                )
                for chunk in _chunk_text(payload["response"]):
                    await websocket.send_json({"type": "chunk", "content": chunk})
                await websocket.send_json({"type": "final", "payload": payload})
        except WebSocketDisconnect:
            return None

    return app


async def _stream_payload(payload: dict) -> AsyncIterator[bytes]:
    for chunk in _chunk_text(payload["response"]):
        yield (json.dumps({"type": "chunk", "content": chunk}) + "\n").encode("utf-8")
    yield (json.dumps({"type": "final", "payload": payload}) + "\n").encode("utf-8")


def _chunk_text(text: str, chunk_size: int = 140) -> Iterable[str]:
    words = text.split()
    chunk: list[str] = []
    length = 0
    for word in words:
        projected = length + len(word) + (1 if chunk else 0)
        if projected > chunk_size:
            yield " ".join(chunk)
            chunk = [word]
            length = len(word)
            continue
        chunk.append(word)
        length = projected
    if chunk:
        yield " ".join(chunk)
