from __future__ import annotations

from forge.state.enums import TaskStatus
from forge.state.store import JSONStateStore

from .conftest import linear_graph


def test_save_load_roundtrip(tmp_path):
    store = JSONStateStore(str(tmp_path))
    state, (a, b, c) = linear_graph()
    a.status = TaskStatus.done
    state.log("dispatch", task_id=a.id, detail="attempt 1")
    store.save(state)

    loaded = store.load(state.project_id)
    assert loaded.project_id == state.project_id
    assert loaded.goal == state.goal
    assert loaded.tasks[a.id].status == TaskStatus.done
    assert len(loaded.events) == len(state.events)
    # full structural equality after a round-trip
    assert loaded.model_dump() == state.model_dump()


def test_atomic_write_leaves_no_temp_and_real_intact(tmp_path):
    store = JSONStateStore(str(tmp_path))
    state, _ = linear_graph()
    store.save(state)
    store.save(state)  # second checkpoint over the first
    assert store.exists(state.project_id)
    # the temp file is renamed away, never left behind
    assert not (tmp_path / f"{state.project_id}.json.tmp").exists()
    # the real checkpoint is valid JSON that reloads
    assert store.load(state.project_id).project_id == state.project_id


def test_list_projects(tmp_path):
    store = JSONStateStore(str(tmp_path))
    s1, _ = linear_graph()
    s2, _ = linear_graph()
    store.save(s1)
    store.save(s2)
    assert set(store.list_projects()) == {s1.project_id, s2.project_id}
