"""Conversation memory MCP agent."""

from __future__ import annotations

from pydantic import BaseModel, Field

from talent_assignment.mcp.server import BaseMCPAgent
from talent_assignment.memory.store import MemoryStore
from talent_assignment.shared.models import ConversationMessage, MessageRole, ServiceHealth


class AppendMessageArgs(BaseModel):
    session_id: str
    role: MessageRole
    content: str
    correlation_id: str = "unknown"
    metadata: dict = Field(default_factory=dict)


class ContextArgs(BaseModel):
    session_id: str
    limit: int = 8


class CacheArgs(BaseModel):
    session_id: str
    cache_key: str
    payload: dict = Field(default_factory=dict)


class CacheLookupArgs(BaseModel):
    session_id: str
    cache_key: str


class MemoryAgent(BaseMCPAgent):
    """Agent dedicated to session context and response caching."""

    def __init__(self, memory_store: MemoryStore) -> None:
        super().__init__(
            name="memory",
            description="Persist and retrieve conversation context and cached agent output.",
        )
        self.memory_store = memory_store
        self.register_tool("append_message", "Append a message to the session history.", AppendMessageArgs, self.append_message)
        self.register_tool("get_session_context", "Fetch recent conversation history.", ContextArgs, self.get_session_context)
        self.register_tool("cache_response", "Store a cached response payload.", CacheArgs, self.cache_response)
        self.register_tool("get_cached_response", "Get a cached response payload.", CacheLookupArgs, self.get_cached_response)

    async def health(self) -> ServiceHealth:
        return ServiceHealth(service=self.name, status="ok")

    async def append_message(self, args: AppendMessageArgs) -> dict:
        await self.memory_store.append_message(
            ConversationMessage(
                session_id=args.session_id,
                role=args.role,
                content=args.content,
                correlation_id=args.correlation_id,
                metadata=args.metadata,
            ),
        )
        return {"status": "stored"}

    async def get_session_context(self, args: ContextArgs) -> dict:
        return (await self.memory_store.get_context(args.session_id, args.limit)).model_dump(mode="json")

    async def cache_response(self, args: CacheArgs) -> dict:
        await self.memory_store.cache_response(args.session_id, args.cache_key, args.payload)
        return {"status": "cached"}

    async def get_cached_response(self, args: CacheLookupArgs) -> dict:
        payload = await self.memory_store.get_cached_response(args.session_id, args.cache_key)
        return {"payload": payload}
