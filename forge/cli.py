"""Command-line interface. (Spec §19)

    forge run "build a hello-world CLI"   # start a new build job
    forge resume <project_id>              # continue a killed/paused run
    forge inspect <project_id>             # print the task graph + event log
    forge list                             # list known runs
"""

from __future__ import annotations

import asyncio

import typer
from rich import print

from forge.config import settings
from forge.logging import configure
from forge.manager.engine import OrchestrationEngine
from forge.state.enums import AgentRole
from forge.state.store import JSONStateStore
from forge.workers.base import Worker
from forge.workers.stub import StubWorker

app = typer.Typer(add_completion=False, help="Forge — multi-agent project builder (Phase 1).")


def _engine() -> OrchestrationEngine:
    store = JSONStateStore(settings.data_dir)
    stub = StubWorker()
    workers: dict[AgentRole, Worker] = {role: stub for role in AgentRole}  # Phase 1: all stub
    return OrchestrationEngine(store, workers)


@app.command()
def run(goal: str):
    """Start a new build job."""
    configure(json_logs=False)
    state = asyncio.run(_engine().start(goal))
    print(f"[bold]{state.project_id}[/] finished: [cyan]{state.status.value}[/]")
    print(f"  tokens: {state.budget.tokens_used}  tasks: {len(state.tasks)}")


@app.command()
def resume(project_id: str):
    """Resume a killed/paused run."""
    configure(json_logs=False)
    state = asyncio.run(_engine().resume(project_id))
    print(f"resumed [bold]{state.project_id}[/]: [cyan]{state.status.value}[/]")


@app.command()
def inspect(project_id: str):
    """Print the task graph + event log for a run."""
    state = JSONStateStore(settings.data_dir).load(project_id)
    print(f"[bold]{state.project_id}[/]  goal: {state.goal}  status: [cyan]{state.status.value}[/]")
    for t in state.tasks.values():
        deps = f" <- {', '.join(t.dependencies)}" if t.dependencies else ""
        print(f"  [{t.status.value:14}] {t.owner.value:8} {t.title}{deps}")
    print(f"  tokens: {state.budget.tokens_used}  events: {len(state.events)}")


@app.command(name="list")
def list_runs():
    """List known runs."""
    store = JSONStateStore(settings.data_dir)
    ids = store.list_projects()
    if not ids:
        print("[dim]no runs yet[/]")
        return
    for pid in ids:
        st = store.load(pid)
        print(f"  {pid}  [cyan]{st.status.value:9}[/]  {st.goal}")


if __name__ == "__main__":
    app()
