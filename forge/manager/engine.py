"""The deterministic orchestration core. (Spec §15)

This is the heart of Phase 1: intake -> decompose -> schedule -> dispatch ->
evaluate -> route -> checkpoint -> terminate. No LLM logic lives here; the
engine *calls* ``reasoning`` for judgments and persists after every mutation.
"""

from __future__ import annotations

import asyncio

from forge.logging import get_logger
from forge.state.enums import AgentRole, ProjectStatus, TaskStatus
from forge.state.models import ProjectState, Task, TaskResult
from forge.state.store import JSONStateStore
from forge.workers.base import Worker, WorkerContext

from . import guardrails, reasoning, scheduler

log = get_logger(__name__)


class OrchestrationEngine:
    def __init__(self, store: JSONStateStore, workers: dict[AgentRole, Worker]):
        self.store = store
        self.workers = workers  # role -> Worker (Phase 1: all map to StubWorker)

    # ---- entry points -------------------------------------------------
    async def start(self, goal: str) -> ProjectState:
        state = ProjectState(goal=goal)
        state.log("intake", detail=goal)
        self.store.save(state)

        tasks = await reasoning.decompose(goal, state)  # LLM (or stub graph)
        for t in tasks:
            state.tasks[t.id] = t
        if scheduler.has_cycle(state):
            raise ValueError("decompose produced a cyclic graph")

        state.status = ProjectStatus.building
        state.log("decompose", detail=f"{len(tasks)} tasks")
        self.store.save(state)
        log.info("start", project_id=state.project_id, tasks=len(tasks))
        return await self.run_loop(state)

    async def resume(self, project_id: str) -> ProjectState:
        state = self.store.load(project_id)
        log.info("resume", project_id=project_id, status=state.status.value)
        return await self.run_loop(state)

    # ---- main loop ----------------------------------------------------
    async def run_loop(self, state: ProjectState) -> ProjectState:
        while True:
            if guardrails.should_stop(state):
                state.status = self._terminal_status(state)
                break

            ready = scheduler.ready_tasks(state)
            if not ready:
                state.status = self._terminal_status(state)
                break

            # mark + dispatch all ready tasks concurrently
            for t in ready:
                t.status = TaskStatus.in_progress
            self.store.save(state)

            results = await asyncio.gather(*(self._dispatch(state, t) for t in ready))

            # evaluate + fold back results sequentially (state is shared)
            for task, result in results:
                await self._handle_result(state, task, result)
                self.store.save(state)

        state.log("terminate", detail=state.status.value)
        self.store.save(state)
        log.info("terminate", project_id=state.project_id, status=state.status.value)
        return state

    @staticmethod
    def _terminal_status(state: ProjectState) -> ProjectStatus:
        return ProjectStatus.done if scheduler.all_done(state) else ProjectStatus.failed

    # ---- dispatch one task -------------------------------------------
    async def _dispatch(self, state: ProjectState, task: Task) -> tuple[Task, TaskResult]:
        worker = self.workers[task.owner]
        ctx = WorkerContext(
            task=task,
            spec_slice=reasoning.spec_slice_for(task, state),
            repo_path=f"{self.store.root}/{state.project_id}_repo",
            token_budget=guardrails.task_token_budget(state),
        )
        task.attempts += 1
        state.log("dispatch", task_id=task.id, detail=f"attempt {task.attempts}")
        result = await worker.run(ctx)
        state.budget.tokens_used += result.tokens_used
        return task, result

    # ---- evaluate + route --------------------------------------------
    async def _handle_result(
        self, state: ProjectState, task: Task, result: TaskResult
    ) -> None:
        verdict = await reasoning.evaluate(task, result, state)  # LLM judgment
        state.log("evaluate", task_id=task.id, detail=verdict.decision)

        if verdict.decision == "accept":
            task.status = TaskStatus.done
            task.result = result
            for nt in result.proposed_tasks:  # integrate proposed work
                if reasoning.accept_proposed(nt, state):
                    state.tasks[nt.id] = nt
                    state.log("integrate", task_id=nt.id, detail=nt.title)
        elif verdict.decision == "revise" and task.attempts < task.max_attempts:
            task.status = TaskStatus.pending  # will become ready, retried
            task.result = result
            task.notes = verdict.feedback
        else:
            # exhausted or unrecoverable -> route backward
            task.status = TaskStatus.failed
            task.result = result
            await reasoning.route_failure(task, verdict, state)
