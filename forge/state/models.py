"""Pydantic v2 models for the canonical project state. (Spec §10.2)

``ProjectState`` is the root object persisted to disk. Everything the system
knows about a build lives here: the task graph, the living spec, an append-only
event log, and budget accounting.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from pydantic import BaseModel, Field

from .enums import AgentRole, ProjectStatus, TaskStatus


def _now() -> datetime:
    return datetime.now(UTC)


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:8]}"


class ArtifactRef(BaseModel):
    """A pointer to a concrete file the build produced."""

    name: str
    path: str  # path in the project repo
    description: str = ""


class ContractRef(BaseModel):
    """A reference (by id) to a Contract a task consumes."""

    contract_id: str


class Contract(BaseModel):
    """The interface that lets subagents work in parallel without colliding."""

    id: str = Field(default_factory=lambda: _id("ctr"))
    name: str
    schema_desc: str  # plain-language or typed shape of the interface
    producer_task: str | None = None
    consumer_tasks: list[str] = Field(default_factory=list)
    description: str = ""


class Decision(BaseModel):
    """A recorded decision and *why* it was made — so workers don't guess."""

    id: str = Field(default_factory=lambda: _id("dec"))
    choice: str
    rationale: str
    alternatives: list[str] = Field(default_factory=list)
    made_by: AgentRole = AgentRole.manager


class Spec(BaseModel):
    """The living spec: decisions, interface contracts, global constraints."""

    summary: str = ""
    decisions: list[Decision] = Field(default_factory=list)
    contracts: list[Contract] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)


class TaskResult(BaseModel):
    """What a worker returns. It may propose new tasks for the Manager to vet."""

    status: TaskStatus
    summary: str = ""
    outputs: list[ArtifactRef] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    proposed_tasks: list[Task] = Field(default_factory=list)
    tokens_used: int = 0


class Task(BaseModel):
    """A node in the task graph."""

    id: str = Field(default_factory=lambda: _id("task"))
    title: str
    description: str = ""
    owner: AgentRole
    status: TaskStatus = TaskStatus.pending
    dependencies: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    inputs: list[ContractRef] = Field(default_factory=list)
    outputs: list[ArtifactRef] = Field(default_factory=list)
    attempts: int = 0
    max_attempts: int = 3
    result: TaskResult | None = None
    notes: str = ""


class Event(BaseModel):
    """One entry in the append-only audit trail."""

    id: str = Field(default_factory=lambda: _id("evt"))
    at: datetime = Field(default_factory=_now)
    actor: AgentRole = AgentRole.manager
    action: str  # e.g. "dispatch", "evaluate", "retry", "checkpoint"
    task_id: str | None = None
    detail: str = ""


class Budget(BaseModel):
    """Token / cost accounting with a hard ceiling."""

    max_total_tokens: int = 2_000_000
    tokens_used: int = 0

    def remaining(self) -> int:
        return self.max_total_tokens - self.tokens_used

    def exhausted(self) -> bool:
        return self.tokens_used >= self.max_total_tokens


class ProjectState(BaseModel):
    """The root object, persisted to disk on every mutation."""

    project_id: str = Field(default_factory=lambda: _id("proj"))
    goal: str
    status: ProjectStatus = ProjectStatus.created
    spec: Spec = Field(default_factory=Spec)
    tasks: dict[str, Task] = Field(default_factory=dict)
    events: list[Event] = Field(default_factory=list)
    budget: Budget = Field(default_factory=Budget)
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)

    def log(self, action: str, **kw) -> None:
        """Append an event and bump updated_at. The engine checkpoints after."""
        self.events.append(Event(action=action, **kw))
        self.updated_at = _now()


# Resolve the forward reference Task -> TaskResult -> Task.
TaskResult.model_rebuild()
Task.model_rebuild()
