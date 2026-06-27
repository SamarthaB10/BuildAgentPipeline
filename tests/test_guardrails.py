from __future__ import annotations

from forge.manager import guardrails
from forge.state.enums import TaskStatus
from forge.state.models import Budget

from .conftest import linear_graph, make_state, make_task


def test_budget_exhaustion_stops():
    state, _ = linear_graph()
    state.budget = Budget(max_total_tokens=100, tokens_used=100)
    assert guardrails.should_stop(state) is True


def test_stuck_detection_stops():
    state, (a, b, c) = linear_graph()
    a.status = TaskStatus.failed  # nothing can run, not all done
    assert guardrails.should_stop(state) is True


def test_thrash_detection_stops():
    # many dispatches, zero completions
    a = make_task("A")
    state = make_state([a])
    for _ in range(13):
        state.log("dispatch", task_id=a.id)
    assert guardrails.should_stop(state) is True


def test_healthy_run_does_not_stop():
    state, _ = linear_graph()
    assert guardrails.should_stop(state) is False


def test_task_token_budget_fair_share():
    state, (a, b, c) = linear_graph()
    state.budget = Budget(max_total_tokens=30_000, tokens_used=0)
    # 3 open tasks -> ~10k each, floored at 1000
    assert guardrails.task_token_budget(state) == 10_000
    a.status = TaskStatus.done
    assert guardrails.task_token_budget(state) == 15_000
