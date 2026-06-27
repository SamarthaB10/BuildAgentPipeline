from __future__ import annotations

import pytest

from forge.manager import reasoning
from forge.manager.engine import OrchestrationEngine
from forge.manager.reasoning import Verdict
from forge.state.enums import AgentRole, TaskStatus
from forge.state.store import JSONStateStore
from forge.workers.stub import StubWorker

from .conftest import linear_graph


def _stub_workers(fail_titles=None):
    w = StubWorker(fail_titles=fail_titles)
    return {r: w for r in AgentRole}


@pytest.fixture
def fixed_graph(monkeypatch):
    """decompose -> a fixed plan/build/test graph; evaluate -> always accept."""
    _, tasks = linear_graph()

    async def fake_decompose(goal, state):
        return tasks

    async def fake_accept(task, result, state):
        return Verdict(decision="accept")

    monkeypatch.setattr(reasoning, "decompose", fake_decompose)
    monkeypatch.setattr(reasoning, "evaluate", fake_accept)
    return tasks


# 20.1 — the headline smoke test
async def test_linear_graph_completes(tmp_path, fixed_graph):
    store = JSONStateStore(str(tmp_path))
    engine = OrchestrationEngine(store, _stub_workers())
    state = await engine.start("build a hello world cli")

    assert state.status.value == "done"
    assert all(t.status == TaskStatus.done for t in state.tasks.values())
    # checkpoint exists and reloads as done
    assert store.load(state.project_id).status.value == "done"


async def test_retry_then_fail(tmp_path, monkeypatch):
    _, tasks = linear_graph()
    plan, build, test = tasks

    async def fake_decompose(goal, state):
        return tasks

    # accept anything that isn't the build task; build always asks to revise
    async def fake_eval(task, result, state):
        if task.title == "Build":
            return Verdict(decision="revise", feedback="try again")
        return Verdict(decision="accept")

    monkeypatch.setattr(reasoning, "decompose", fake_decompose)
    monkeypatch.setattr(reasoning, "evaluate", fake_eval)

    store = JSONStateStore(str(tmp_path))
    engine = OrchestrationEngine(store, _stub_workers(fail_titles={"Build"}))
    state = await engine.start("goal")

    assert state.status.value == "failed"
    assert state.tasks[plan.id].status == TaskStatus.done
    assert state.tasks[build.id].status == TaskStatus.failed
    assert state.tasks[build.id].attempts == build.max_attempts
    # downstream task was routed to blocked
    assert state.tasks[test.id].status == TaskStatus.blocked


async def test_concurrent_ready_tasks_all_dispatch(tmp_path, monkeypatch):
    from .conftest import make_task

    a = make_task("A")
    b = make_task("B")  # independent — both ready at once

    async def fake_decompose(goal, state):
        return [a, b]

    async def fake_accept(task, result, state):
        return Verdict(decision="accept")

    monkeypatch.setattr(reasoning, "decompose", fake_decompose)
    monkeypatch.setattr(reasoning, "evaluate", fake_accept)

    store = JSONStateStore(str(tmp_path))
    engine = OrchestrationEngine(store, _stub_workers())
    state = await engine.start("goal")

    assert state.status.value == "done"
    assert all(t.status == TaskStatus.done for t in state.tasks.values())
    # both dispatched in the same loop iteration
    dispatches = [e for e in state.events if e.action == "dispatch"]
    assert len(dispatches) == 2


async def test_resume_continues_half_finished_run(tmp_path, monkeypatch):
    # Build a state where Plan is already done, Build/Test pending; persist it.
    state, (plan, build, test) = linear_graph()
    plan.status = TaskStatus.done
    store = JSONStateStore(str(tmp_path))
    store.save(state)

    async def fake_accept(task, result, state):
        return Verdict(decision="accept")

    monkeypatch.setattr(reasoning, "evaluate", fake_accept)

    engine = OrchestrationEngine(store, _stub_workers())
    resumed = await engine.resume(state.project_id)

    assert resumed.status.value == "done"
    assert all(t.status == TaskStatus.done for t in resumed.tasks.values())
    # Plan was not re-dispatched (already done before resume)
    plan_dispatches = [
        e for e in resumed.events if e.action == "dispatch" and e.task_id == plan.id
    ]
    assert plan_dispatches == []
