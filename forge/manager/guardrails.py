"""Cheap deterministic safety so a run can never burn unbounded tokens or spin
forever. (Spec §18)
"""

from __future__ import annotations

from forge.state.enums import TaskStatus
from forge.state.models import ProjectState

from . import scheduler


def should_stop(state: ProjectState) -> bool:
    if state.budget.exhausted():
        state.log("guardrail", detail="budget exhausted")
        return True
    if scheduler.is_stuck(state):
        state.log("guardrail", detail="no progress possible")
        return True
    if _thrashing(state):
        state.log("guardrail", detail="retry thrash detected")
        return True
    return False


def _thrashing(state: ProjectState, limit: int = 12) -> bool:
    # too many total dispatch attempts across the run = something is looping
    dispatches = sum(1 for e in state.events if e.action == "dispatch")
    completed = sum(1 for t in state.tasks.values() if t.status == TaskStatus.done)
    return dispatches > limit and completed == 0


def task_token_budget(state: ProjectState) -> int:
    remaining = state.budget.remaining()
    open_tasks = max(1, sum(t.status != TaskStatus.done for t in state.tasks.values()))
    return max(1000, remaining // open_tasks)  # rough fair share
