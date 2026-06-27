"""structlog setup.

Console output is rendered by ``rich`` for humans; the same events can be
emitted as JSON when ``FORGE_LOG_JSON=1`` so a run is reconstructable from logs
alone. Every engine action logs ``{project_id, task_id, action, status, ...}``.
"""

from __future__ import annotations

import logging
import os

import structlog

_configured = False


def configure(json_logs: bool | None = None, level: int = logging.INFO) -> None:
    """Configure structlog once. Idempotent."""
    global _configured
    if _configured:
        return

    if json_logs is None:
        json_logs = os.environ.get("FORGE_LOG_JSON", "") not in ("", "0", "false")

    renderer: structlog.types.Processor = (
        structlog.processors.JSONRenderer()
        if json_logs
        else structlog.dev.ConsoleRenderer(colors=True)
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        cache_logger_on_first_use=True,
    )
    _configured = True


def get_logger(*args, **kwargs):  # thin pass-through so call sites import from here
    configure()
    return structlog.get_logger(*args, **kwargs)
