"""Conversation memory storage backends."""

from __future__ import annotations

import abc
from collections import defaultdict

from talent_assignment.shared.models import ConversationContext, ConversationMessage, JsonDict


class MemoryStore(abc.ABC):
    """Abstract memory storage for conversations and caches."""

    @abc.abstractmethod
    async def append_message(self, message: ConversationMessage) -> None:
        raise NotImplementedError

    @abc.abstractmethod
    async def get_context(self, session_id: str, limit: int = 8) -> ConversationContext:
        raise NotImplementedError

    @abc.abstractmethod
    async def cache_response(self, session_id: str, cache_key: str, payload: JsonDict) -> None:
        raise NotImplementedError

    @abc.abstractmethod
    async def get_cached_response(self, session_id: str, cache_key: str) -> JsonDict | None:
        raise NotImplementedError


class InMemoryMemoryStore(MemoryStore):
    """In-memory session storage."""

    def __init__(self) -> None:
        self._messages: dict[str, list[ConversationMessage]] = defaultdict(list)
        self._cache: dict[str, dict[str, JsonDict]] = defaultdict(dict)

    async def append_message(self, message: ConversationMessage) -> None:
        self._messages[message.session_id].append(message)

    async def get_context(self, session_id: str, limit: int = 8) -> ConversationContext:
        return ConversationContext(
            session_id=session_id,
            messages=self._messages.get(session_id, [])[-limit:],
            cached_responses=self._cache.get(session_id, {}),
        )

    async def cache_response(self, session_id: str, cache_key: str, payload: JsonDict) -> None:
        self._cache[session_id][cache_key] = payload

    async def get_cached_response(self, session_id: str, cache_key: str) -> JsonDict | None:
        return self._cache.get(session_id, {}).get(cache_key)
