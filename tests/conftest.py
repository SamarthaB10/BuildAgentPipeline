"""Shared test fixtures/helpers.

These build hand-crafted task graphs so the deterministic engine and scheduler
can be tested without any LLM calls.
"""

from __future__ import annotations

from forge.state.enums import AgentRole, TaskStatus
from forge.state.models import ProjectState, Task


def make_task(title: str, *, deps: list[str] | None = None, owner=AgentRole.build, **kw) -> Task:
    return Task(title=title, owner=owner, dependencies=deps or [], **kw)


def make_state(tasks: list[Task], **kw) -> ProjectState:
    return ProjectState(goal="test goal", tasks={t.id: t for t in tasks}, **kw)


def linear_graph() -> tuple[ProjectState, list[Task]]:
    """plan -> build -> test, all pending."""
    a = make_task("Plan", owner=AgentRole.plan)
    b = make_task("Build", owner=AgentRole.build, deps=[a.id])
    c = make_task("Test", owner=AgentRole.test, deps=[b.id])
    return make_state([a, b, c]), [a, b, c]


__all__ = ["make_task", "make_state", "linear_graph", "TaskStatus", "AgentRole"]
