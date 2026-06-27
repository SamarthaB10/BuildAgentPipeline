from __future__ import annotations

import json

import pytest

from forge.llm.client import LLMClient, _extract_json
from forge.manager import reasoning, scheduler
from forge.state.enums import AgentRole, TaskStatus
from forge.state.models import Contract, ProjectState, Spec, Task, TaskResult


def test_decompose_stub_is_a_valid_acyclic_graph():
    tasks = reasoning.decompose_stub("build a thing")
    assert [t.owner for t in tasks] == [AgentRole.plan, AgentRole.build, AgentRole.test]
    state = ProjectState(goal="g", tasks={t.id: t for t in tasks})
    assert scheduler.has_cycle(state) is False
    # build depends on plan, test depends on build
    assert tasks[1].dependencies == [tasks[0].id]
    assert tasks[2].dependencies == [tasks[1].id]


async def test_decompose_llm_parses_indices_to_ids(monkeypatch):
    payload = {
        "tasks": [
            {"title": "Plan", "owner": "plan", "acceptance_criteria": ["a"], "dependencies": []},
            {"title": "Build", "owner": "build", "dependencies": [0]},
            {"title": "Test", "owner": "test", "dependencies": [1]},
        ]
    }

    class FakeClient:
        async def complete_json(self, **kw):
            return payload, 123

    monkeypatch.setattr(reasoning, "_llm_enabled", lambda: True)
    monkeypatch.setattr(reasoning, "_client", lambda: FakeClient())

    state = ProjectState(goal="g")
    tasks = await reasoning.decompose("g", state)

    assert [t.title for t in tasks] == ["Plan", "Build", "Test"]
    # dependency indices were converted to the generated ids
    assert tasks[1].dependencies == [tasks[0].id]
    assert tasks[2].dependencies == [tasks[1].id]
    # reasoning accounted its own LLM tokens against the shared budget
    assert state.budget.tokens_used == 123
    probe = ProjectState(goal="g", tasks={t.id: t for t in tasks})
    assert scheduler.has_cycle(probe) is False


async def test_decompose_rejects_cyclic_graph(monkeypatch):
    # two tasks each depending on the other
    payload = {
        "tasks": [
            {"title": "A", "owner": "build", "dependencies": [1]},
            {"title": "B", "owner": "build", "dependencies": [0]},
        ]
    }

    class FakeClient:
        async def complete_json(self, **kw):
            return payload, 5

    monkeypatch.setattr(reasoning, "_llm_enabled", lambda: True)
    monkeypatch.setattr(reasoning, "_client", lambda: FakeClient())

    with pytest.raises(ValueError):
        await reasoning.decompose("g", ProjectState(goal="g"))


def test_spec_slice_returns_only_relevant_contracts():
    producer = Task(title="produce", owner=AgentRole.build)
    consumer = Task(title="consume", owner=AgentRole.build)
    other = Task(title="other", owner=AgentRole.build)

    relevant = Contract(
        name="Transcript",
        schema_desc="list[{text,start,end}]",
        producer_task=producer.id,
        consumer_tasks=[consumer.id],
    )
    unrelated = Contract(name="Unrelated", schema_desc="x", producer_task=other.id)

    state = ProjectState(
        goal="g",
        tasks={t.id: t for t in (producer, consumer, other)},
        spec=Spec(contracts=[relevant, unrelated], constraints=["python only"]),
    )

    sl = reasoning.spec_slice_for(producer, state)
    assert [c.name for c in sl.contracts] == ["Transcript"]
    assert sl.constraints == ["python only"]

    sl_consumer = reasoning.spec_slice_for(consumer, state)
    assert [c.name for c in sl_consumer.contracts] == ["Transcript"]

    sl_other = reasoning.spec_slice_for(other, state)
    assert [c.name for c in sl_other.contracts] == ["Unrelated"]


def test_evaluate_stub_maps_status_to_decision():
    task = Task(title="t", owner=AgentRole.build)
    assert reasoning._evaluate_stub(task, TaskResult(status=TaskStatus.done)).decision == "accept"
    assert (
        reasoning._evaluate_stub(task, TaskResult(status=TaskStatus.needs_revision)).decision
        == "revise"
    )
    assert reasoning._evaluate_stub(task, TaskResult(status=TaskStatus.failed)).decision == "fail"


def test_accept_proposed_vets_tasks():
    existing = Task(title="existing", owner=AgentRole.build)
    state = ProjectState(goal="g", tasks={existing.id: existing})

    good = Task(title="new", owner=AgentRole.build, dependencies=[existing.id])
    assert reasoning.accept_proposed(good, state) is True

    blank = Task(title="   ", owner=AgentRole.build)
    assert reasoning.accept_proposed(blank, state) is False

    dangling = Task(title="dangling", owner=AgentRole.build, dependencies=["task_nope"])
    assert reasoning.accept_proposed(dangling, state) is False


# ---- LLM client JSON handling -------------------------------------------- #
def test_extract_json_tolerates_fences_and_prose():
    assert _extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert _extract_json('Sure! {"a": 1} hope that helps') == {"a": 1}
    with pytest.raises(json.JSONDecodeError):
        _extract_json("no json here")


async def test_complete_json_repairs_bad_json():
    """First response is unparseable; the client asks for a fix and succeeds."""

    class Block:
        type = "text"

        def __init__(self, text):
            self.text = text

    class Usage:
        input_tokens = 10
        output_tokens = 5

    class Msg:
        def __init__(self, text):
            self.content = [Block(text)]
            self.usage = Usage()

    calls = {"n": 0}

    class FakeMessages:
        async def create(self, **kw):
            calls["n"] += 1
            return Msg("oops not json" if calls["n"] == 1 else '{"decision": "accept"}')

    client = object.__new__(LLMClient)  # bypass __init__ (no anthropic import)
    client._c = type("C", (), {"messages": FakeMessages()})()

    payload, tokens = await client.complete_json(
        model="m", system="s", user="u", repair_attempts=1
    )
    assert payload == {"decision": "accept"}
    assert calls["n"] == 2  # it retried once
    assert tokens == 30  # tokens accumulated across both calls
