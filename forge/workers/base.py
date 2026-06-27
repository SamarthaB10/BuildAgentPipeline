"""The one protocol every worker implements. (Spec §12.1)

The Manager builds a *narrow* ``WorkerContext`` per dispatch — only the spec
slice and contracts the task touches, never the whole project. That is what
keeps workers stateless and cheap. ``run`` is async so the engine can fan out
multiple ready tasks concurrently.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import BaseModel

from forge.state.models import Spec, Task, TaskResult


class WorkerContext(BaseModel):
    """The focused slice of state a worker is allowed to see.

    Workers are stateless; everything they need to do their job is in here.
    """

    task: Task
    spec_slice: Spec  # only the contracts/decisions relevant to this task
    repo_path: str  # scoped path the worker may read/write
    token_budget: int  # cap for this single task


@runtime_checkable
class Worker(Protocol):
    role: str

    async def run(self, ctx: WorkerContext) -> TaskResult: ...
