"""Structured logging helpers with correlation IDs."""

from __future__ import annotations

import contextvars
import logging
from collections.abc import MutableMapping
from uuid import uuid4


_correlation_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "correlation_id",
    default="unknown",
)


class CorrelationIdFilter(logging.Filter):
    """Inject the active correlation ID into log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = get_correlation_id()
        return True


def configure_logging(level: str = "INFO") -> None:
    """Configure root logging once for the process."""

    root_logger = logging.getLogger()
    if getattr(root_logger, "_talent_assignment_configured", False):
        root_logger.setLevel(level.upper())
        return

    handler = logging.StreamHandler()
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)s [%(correlation_id)s] %(name)s - %(message)s",
        ),
    )
    handler.addFilter(CorrelationIdFilter())

    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(level.upper())
    setattr(root_logger, "_talent_assignment_configured", True)


def set_correlation_id(value: str | None = None) -> str:
    """Set and return the correlation ID for the active context."""

    correlation_id = value or str(uuid4())
    _correlation_id_var.set(correlation_id)
    return correlation_id


def get_correlation_id() -> str:
    """Read the correlation ID for the active context."""

    return _correlation_id_var.get()


def bind_context(target: MutableMapping[str, str], **values: str) -> MutableMapping[str, str]:
    """Inject shared metadata into a mutable mapping."""

    target.update(values)
    target.setdefault("correlation_id", get_correlation_id())
    return target
