from __future__ import annotations

from forge.manager import scheduler
from forge.state.enums import TaskStatus

from .conftest import linear_graph, make_state, make_task


def test_ready_tasks_respects_dependencies():
    state, (a, b, c) = linear_graph()
    # only the dependency-free task is ready initially
    ready = scheduler.ready_tasks(state)
    assert [t.id for t in ready] == [a.id]

    # finishing A unlocks B (but not C)
    a.status = TaskStatus.done
    ready = scheduler.ready_tasks(state)
    assert [t.id for t in ready] == [b.id]


def test_deps_satisfied_and_dep_failed():
    state, (a, b, c) = linear_graph()
    assert scheduler.deps_satisfied(a, state) is True
    assert scheduler.deps_satisfied(b, state) is False
    a.status = TaskStatus.failed
    assert scheduler.dep_failed(b, state) is True


def test_has_cycle_detects_cycle():
    a = make_task("A")
    b = make_task("B", deps=[a.id])
    a.dependencies = [b.id]  # introduce a cycle
    state = make_state([a, b])
    assert scheduler.has_cycle(state) is True


def test_has_cycle_false_on_dag():
    state, _ = linear_graph()
    assert scheduler.has_cycle(state) is False


def test_all_done_and_is_stuck():
    state, (a, b, c) = linear_graph()
    assert scheduler.all_done(state) is False
    assert scheduler.is_stuck(state) is False  # A is ready

    # A failed, nothing else can run -> stuck, not done
    a.status = TaskStatus.failed
    assert scheduler.is_stuck(state) is True
    assert scheduler.all_done(state) is False

    for t in (a, b, c):
        t.status = TaskStatus.done
    assert scheduler.all_done(state) is True
    assert scheduler.is_stuck(state) is False
