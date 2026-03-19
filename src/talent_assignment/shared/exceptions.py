"""Application exception hierarchy."""

from __future__ import annotations


class TalentAssignmentError(Exception):
    """Base exception for all application errors."""


class ConfigurationError(TalentAssignmentError):
    """Raised when the application configuration is invalid."""


class MCPProtocolError(TalentAssignmentError):
    """Raised when an MCP request is malformed or unsupported."""


class ToolExecutionError(TalentAssignmentError):
    """Raised when a registered MCP tool fails."""


class AgentRoutingError(TalentAssignmentError):
    """Raised when the orchestrator cannot determine a valid route."""


class IndexingError(TalentAssignmentError):
    """Raised when repository parsing or indexing fails."""


class GraphQueryError(TalentAssignmentError):
    """Raised when graph lookups or traversals fail."""


class MemoryStoreError(TalentAssignmentError):
    """Raised when conversation memory operations fail."""
