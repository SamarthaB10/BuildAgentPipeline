"""Pure functions over the task graph — no side effects, trivially testable.
(Spec §14)
"""

from __future__ import annotations

from forge.state.enums import TaskStatus
from forge.state.models import ProjectState, Task


def deps_satisfied(task: Task, state: ProjectState) -> bool:
    return all(state.tasks[d].status == TaskStatus.done for d in task.dependencies)


def dep_failed(task: Task, state: ProjectState) -> bool:
    return any(
        state.tasks[d].status in (TaskStatus.failed, TaskStatus.blocked)
        for d in task.dependencies
    )


def ready_tasks(state: ProjectState) -> list[Task]:
    """Tasks eligible to dispatch right now."""
    out: list[Task] = []
    for t in state.tasks.values():
        if t.status in (TaskStatus.pending, TaskStatus.ready) and deps_satisfied(t, state):
            out.append(t)
    return out


def has_cycle(state: ProjectState) -> bool:
    """Guard: the task graph must be a DAG. Run after any graph mutation."""
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {tid: WHITE for tid in state.tasks}

    def visit(tid: str) -> bool:
        color[tid] = GRAY
        for d in state.tasks[tid].dependencies:
            if color.get(d) == GRAY:
                return True
            if color.get(d) == WHITE and visit(d):
                return True
        color[tid] = BLACK
        return False

    return any(color[t] == WHITE and visit(t) for t in state.tasks)


def all_done(state: ProjectState) -> bool:
    return all(t.status == TaskStatus.done for t in state.tasks.values())


def is_stuck(state: ProjectState) -> bool:
    """No ready tasks, not all done = the graph can make no further progress."""
    return not ready_tasks(state) and not all_done(state)
