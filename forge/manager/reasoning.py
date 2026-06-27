"""Manager reasoning — the LLM-backed judgment calls. (Spec §16)

Each function builds a tight prompt, calls the LLM client, parses a structured
JSON response, and returns a typed object. They make *judgments*; the engine
owns scheduling, dispatch, and persistence.

Every async judgment ships with a **deterministic stub fallback** used when no
``ANTHROPIC_API_KEY`` is configured (Phase 1 smoke tests run with zero LLM
calls) and a **real LLM path** behind ``LLMClient`` when a key is present.

Token accounting note: the reasoning calls add their own LLM token usage to the
shared ``state.budget`` so the global ceiling stays accurate. They do not
schedule, route, or persist — that stays in the engine.
"""

from __future__ import annotations

from pydantic import BaseModel

from forge.config import settings
from forge.logging import get_logger
from forge.state.enums import AgentRole, TaskStatus
from forge.state.models import ProjectState, Spec, Task, TaskResult

from . import scheduler

log = get_logger(__name__)


class Verdict(BaseModel):
    decision: str  # "accept" | "revise" | "fail"
    feedback: str = ""
    suspected_owner: str = ""  # for routing: which role likely caused the failure


# --------------------------------------------------------------------------- #
# LLM client helper (lazy, optional)                                          #
# --------------------------------------------------------------------------- #
def _llm_enabled() -> bool:
    return bool(settings.anthropic_api_key)


def _client():
    from forge.llm.client import LLMClient  # lazy import keeps anthropic optional

    return LLMClient()


# --------------------------------------------------------------------------- #
# decompose                                                                   #
# --------------------------------------------------------------------------- #
_DECOMPOSE_SYSTEM = (
    "You are the Manager of a software-build pipeline. Break the user's goal into a "
    "minimal DAG of tasks. Each task names an owner agent (plan|research|build|test), "
    "a clear description, acceptance criteria, and dependency task indices (0-based "
    "indices into the tasks array you return). Return ONLY JSON matching this schema: "
    '{"tasks": [{"title": str, "owner": str, "description": str, '
    '"acceptance_criteria": [str], "dependencies": [int]}]}. '
    "No prose, no markdown."
)


def decompose_stub(goal: str) -> list[Task]:
    """A fixed plan -> build -> test graph so the engine can be smoke-tested with
    zero LLM calls."""
    plan = Task(
        title="Plan the project",
        owner=AgentRole.plan,
        description=f"Produce a spec and task graph for: {goal}",
        acceptance_criteria=["A spec and task DAG exist"],
    )
    build = Task(
        title="Build the project",
        owner=AgentRole.build,
        description="Implement the project against the spec",
        acceptance_criteria=["Code compiles and meets the spec"],
        dependencies=[plan.id],
    )
    test = Task(
        title="Test the project",
        owner=AgentRole.test,
        description="Verify the build meets acceptance criteria",
        acceptance_criteria=["All acceptance tests pass"],
        dependencies=[build.id],
    )
    return [plan, build, test]


def _parse_owner(raw: str) -> AgentRole:
    try:
        return AgentRole(raw.strip().lower())
    except ValueError:
        return AgentRole.build  # safe default for an unrecognized owner


def _tasks_from_payload(payload: dict) -> list[Task]:
    """Convert decompose JSON (deps as indices) into Tasks (deps as ids)."""
    raw_tasks = payload.get("tasks", [])
    tasks = [
        Task(
            title=rt.get("title", "untitled"),
            owner=_parse_owner(rt.get("owner", "build")),
            description=rt.get("description", ""),
            acceptance_criteria=list(rt.get("acceptance_criteria", [])),
            max_attempts=settings.max_task_attempts,
        )
        for rt in raw_tasks
    ]
    # second pass: map dependency indices -> generated ids
    for task, rt in zip(tasks, raw_tasks, strict=False):
        deps = []
        for idx in rt.get("dependencies", []):
            if isinstance(idx, int) and 0 <= idx < len(tasks) and idx != tasks.index(task):
                deps.append(tasks[idx].id)
        task.dependencies = deps
    return tasks


async def decompose(goal: str, state: ProjectState) -> list[Task]:
    """Produce the initial task graph. LLM path when a key is set, else the stub."""
    if not _llm_enabled():
        log.info("decompose.stub", goal=goal)
        return decompose_stub(goal)

    user = goal
    if state.spec.constraints:
        user += "\n\nGlobal constraints:\n" + "\n".join(f"- {c}" for c in state.spec.constraints)

    payload, tokens = await _client().complete_json(
        model=settings.manager_model, system=_DECOMPOSE_SYSTEM, user=user
    )
    state.budget.tokens_used += tokens
    tasks = _tasks_from_payload(payload)

    # validate acyclic before returning (Spec §16.2)
    probe = ProjectState(goal=goal, tasks={t.id: t for t in tasks})
    if scheduler.has_cycle(probe):
        raise ValueError("decompose produced a cyclic task graph")
    return tasks


# --------------------------------------------------------------------------- #
# evaluate                                                                     #
# --------------------------------------------------------------------------- #
_EVALUATE_SYSTEM = (
    "Given a task, its acceptance criteria, and the worker's result, decide: "
    "accept / revise / fail. If revise, give specific, actionable feedback. If the "
    "failure looks like it stems from an earlier task (bad spec, missing research), "
    "name the suspected owner. Return ONLY JSON: "
    '{"decision": "accept|revise|fail", "feedback": str, "suspected_owner": str}.'
)


def _evaluate_stub(task: Task, result: TaskResult) -> Verdict:
    if result.status == TaskStatus.done:
        return Verdict(decision="accept")
    if result.status == TaskStatus.needs_revision:
        return Verdict(
            decision="revise",
            feedback="; ".join(result.errors) or "worker requested revision",
        )
    return Verdict(decision="fail", feedback="; ".join(result.errors))


async def evaluate(task: Task, result: TaskResult, state: ProjectState) -> Verdict:
    """Judge a worker result against the task's acceptance criteria."""
    if not _llm_enabled():
        return _evaluate_stub(task, result)

    user = (
        f"TASK: {task.title}\n"
        f"DESCRIPTION: {task.description}\n"
        f"ACCEPTANCE CRITERIA:\n" + "\n".join(f"- {c}" for c in task.acceptance_criteria) + "\n\n"
        f"WORKER RESULT STATUS: {result.status.value}\n"
        f"WORKER SUMMARY: {result.summary}\n"
        f"WORKER ERRORS: {'; '.join(result.errors) or 'none'}"
    )
    payload, tokens = await _client().complete_json(
        model=settings.manager_model, system=_EVALUATE_SYSTEM, user=user
    )
    state.budget.tokens_used += tokens
    return Verdict(
        decision=str(payload.get("decision", "fail")).strip().lower(),
        feedback=str(payload.get("feedback", "")),
        suspected_owner=str(payload.get("suspected_owner", "")),
    )


# --------------------------------------------------------------------------- #
# route_failure (deterministic in Phase 1)                                    #
# --------------------------------------------------------------------------- #
async def route_failure(task: Task, verdict: Verdict, state: ProjectState) -> None:
    """On an unrecoverable failure, block downstream work and log the suspected
    owner. In later phases this reopens a Plan/Research task instead."""
    blocked = []
    for t in state.tasks.values():
        if task.id in t.dependencies and t.status not in (
            TaskStatus.done,
            TaskStatus.failed,
        ):
            t.status = TaskStatus.blocked
            blocked.append(t.id)
    state.log(
        "route_failure",
        task_id=task.id,
        detail=f"suspected_owner={verdict.suspected_owner or 'unknown'} "
        f"blocked={len(blocked)}",
    )


# --------------------------------------------------------------------------- #
# deterministic helpers                                                        #
# --------------------------------------------------------------------------- #
def spec_slice_for(task: Task, state: ProjectState) -> Spec:
    """Return a Spec containing only the contracts this task produces or consumes,
    plus global constraints. Keeps the WorkerContext narrow. No LLM call."""
    consumed_ids = {ref.contract_id for ref in task.inputs}
    relevant = [
        c
        for c in state.spec.contracts
        if c.producer_task == task.id
        or task.id in c.consumer_tasks
        or c.id in consumed_ids
    ]
    return Spec(
        summary=state.spec.summary,
        contracts=relevant,
        constraints=list(state.spec.constraints),
    )


def accept_proposed(task: Task, state: ProjectState) -> bool:
    """Cheap vet of a worker-proposed task before folding it into the graph."""
    if not task.title.strip():
        return False
    if task.id in state.tasks:
        return False  # don't clobber an existing node
    # dependencies must reference known tasks (or other proposed-and-accepted ones)
    return all(dep in state.tasks or dep == task.id for dep in task.dependencies)
