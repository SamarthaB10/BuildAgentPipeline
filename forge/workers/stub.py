"""Phase 1 test double. (Spec §12.2)

Fakes a worker so we can exercise the full Manager loop before any real agents
exist. Behavior is controlled by the task title for deterministic tests.
"""

from __future__ import annotations

import asyncio

from forge.state.enums import TaskStatus
from forge.state.models import ArtifactRef, TaskResult
from forge.workers.base import WorkerContext


class StubWorker:
    role = "stub"

    def __init__(self, fail_titles: set[str] | None = None):
        self.fail_titles = fail_titles or set()

    async def run(self, ctx: WorkerContext) -> TaskResult:
        await asyncio.sleep(0)  # yield, simulate async work
        if ctx.task.title in self.fail_titles:
            return TaskResult(
                status=TaskStatus.needs_revision,
                summary=f"stub deliberately failed: {ctx.task.title}",
                errors=["simulated failure"],
                tokens_used=10,
            )
        return TaskResult(
            status=TaskStatus.done,
            summary=f"stub completed: {ctx.task.title}",
            outputs=[ArtifactRef(name=ctx.task.title, path=f"stub/{ctx.task.id}.txt")],
            tokens_used=10,
        )
