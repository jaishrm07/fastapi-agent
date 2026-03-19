"""Gateway request and response models."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    session_id: str
    message: str
    stream: bool = False
    repository_path: str | None = None


class IndexRequest(BaseModel):
    repository_path: str | None = None
    repository_url: str | None = None
    destination_path: str | None = None
    branch: str = "master"
    clear_existing: bool = True
    changed_files: list[str] | None = None


class ChatResponse(BaseModel):
    session_id: str
    response: str
    cached: bool
    analysis: dict = Field(default_factory=dict)
    routing: dict = Field(default_factory=dict)
    agent_outputs: list[dict] = Field(default_factory=list)
