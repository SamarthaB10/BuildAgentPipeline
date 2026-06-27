"""Enumerations for project, task, and agent state. (Spec §10.1)"""

from __future__ import annotations

from enum import Enum


class ProjectStatus(str, Enum):
    created = "created"
    planning = "planning"
    building = "building"
    testing = "testing"
    done = "done"
    failed = "failed"
    paused = "paused"


class TaskStatus(str, Enum):
    pending = "pending"  # created, deps not yet satisfied
    ready = "ready"  # deps satisfied, awaiting dispatch
    in_progress = "in_progress"  # dispatched to a worker
    needs_revision = "needs_revision"  # failed eval, retryable
    blocked = "blocked"  # a dependency failed
    done = "done"
    failed = "failed"  # exhausted attempts


class AgentRole(str, Enum):
    manager = "manager"
    plan = "plan"
    research = "research"
    build = "build"
    test = "test"
