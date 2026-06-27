# Forge — a multi-agent project-building pipeline

Forge is a multi-agent pipeline that **builds software projects**. You give it a
goal ("build an AI video editor that removes silences from a clip"), and a team of
specialized agents — coordinated by a **Manager** — plans it, researches what it
needs, builds it in parallel pieces, tests it, and loops back to fix what's broken,
until the project is done.

The orchestration is **custom and model-agnostic** (no heavy framework) so every
decision in the loop is understood and controllable.

> **This README tracks the live state of the build and is updated every phase.**

---

## Status

| Phase | Deliverable | Status |
|---|---|---|
| **1** | **Project setup + Manager agent** | ✅ **Done** |
| 2 | Plan agent | ⬜ Not started |
| 3 | Research agent | ⬜ Not started |
| 4 | Build agent + subagent fan-out | ⬜ Not started |
| 5 | Test agent | ⬜ Not started |
| 6 | Integration + hardening (builds the reference video editor) | ⬜ Not started |

**Current capability:** the Manager runs a job end-to-end through its full loop —
decompose → schedule → dispatch → evaluate → route → checkpoint → terminate —
driven by a **stub worker**. When the real Plan/Research/Build/Test agents arrive,
each drops into the same dispatch slot with no changes to the Manager.

---

## Architecture

A **hierarchical orchestrator-worker** shape. One Manager owns the loop and the
state; it dispatches work to stateless workers and judges what comes back. Results
flow *up* to the Manager, never sideways between workers.

```
                       ┌──────────────┐
                       │   Manager    │  owns the loop + the state
                       └──────┬───────┘
          ┌───────────┬───────┼────────┬────────────┐
          ▼           ▼       ▼        ▼             ▼
       ┌──────┐  ┌────────┐ ┌─────┐ ┌──────┐   (results flow back
       │ Plan │  │Research│ │Build│ │ Test │    UP to the Manager,
       └──────┘  └────────┘ └──┬──┘ └──────┘    never sideways)
                               │
                   ┌───────────┼───────────┐
                   ▼           ▼           ▼
               ┌───────┐  ┌───────┐  ┌───────┐
               │ Sub A │  │ Sub B │  │ Sub C │   Build fan-out (Phase 4)
               └───────┘  └───────┘  └───────┘
```

Two load-bearing principles:

1. **Workers are stateless; the Manager is the only thing with whole-job memory.**
   A worker gets a focused task plus the narrow slice of state it needs, does its
   job, returns a structured result, and forgets.
2. **Agents communicate through shared state, not message-passing.** No agent's raw
   text output is fed as another's input — fidelity leaks at every such handoff.

### Engine vs. judgment

The Manager is split in two:

- **Orchestration engine** — *deterministic Python*: scheduling, dependency
  resolution, persistence, budget accounting, retries, loop detection. No LLM calls;
  fully unit-tested.
- **Manager reasoning** — *LLM calls* for the judgment calls only: decompose a goal,
  evaluate a result, route a failure to its owner, decide when to replan.

The engine *calls* reasoning as a function. This split is the difference between a
system you can debug and a black box.

---

## Shared state — the spine

The canonical `ProjectState` (persisted to disk on every mutation) holds:

- **Task graph** — a DAG of `Task` nodes with dependencies; the Manager walks it to
  decide what runs next.
- **Spec** — a living record of decisions + their rationale, plus the **interface
  contracts** between pieces (what lets Build subagents work in parallel without
  guessing).
- **Event log** — append-only audit trail of every action (replayable for debugging).
- **Budget** — token accounting with a hard ceiling.

Every action appends an `Event` and writes the whole state to disk via an atomic
temp-then-rename, so a crash mid-write never corrupts the checkpoint and any run is
resumable.

---

## Project layout

```
forge/
├── config.py              # pydantic-settings: model names, paths, budgets
├── logging.py             # structlog setup (console + JSON)
├── cli.py                 # forge run / resume / inspect / list
├── state/
│   ├── enums.py           # ProjectStatus, TaskStatus, AgentRole
│   ├── models.py          # ProjectState, Task, Spec, Contract, Event, Budget
│   └── store.py           # JSONStateStore: atomic save / load / resume
├── manager/
│   ├── engine.py          # OrchestrationEngine: the deterministic loop
│   ├── scheduler.py       # ready-task selection, cycle/stuck detection
│   ├── reasoning.py       # LLM judgments + deterministic stub fallbacks
│   └── guardrails.py      # budget caps, thrash + stuck detection
├── workers/
│   ├── base.py            # Worker protocol + WorkerContext
│   └── stub.py            # StubWorker (Phase 1 test double)
└── llm/
    └── client.py          # thin Anthropic wrapper + token accounting + JSON repair
tests/                     # scheduler, store, guardrails, engine, reasoning
```

---

## Setup

Requires Python 3.11+.

```bash
# with uv (recommended)
uv venv && uv pip install -e ".[dev]"

# or with stdlib venv + pip
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# configure
cp .env.example .env   # then fill in ANTHROPIC_API_KEY (optional in Phase 1)
```

**Models** are config, never hard-coded (`forge/config.py` / `.env`):

- `FORGE_MANAGER_MODEL` — strong reasoning model for the Manager (default
  `claude-sonnet-4-6`).
- `FORGE_WORKER_MODEL` — cheaper/faster model for narrow subagents (default
  `claude-haiku-4-5-20251001`).

> Phase 1 runs **with no API key**: `reasoning` falls back to deterministic stubs
> (a fixed plan→build→test graph and a status-based evaluator) so the whole loop is
> exercisable offline. Set `ANTHROPIC_API_KEY` to switch on the real LLM path.

---

## Usage

```bash
forge run "build a hello-world CLI"   # start a build job; watch it complete via the stub
forge inspect <project_id>             # print the task graph + token count + event total
forge resume <project_id>              # continue a killed/paused run from its checkpoint
forge list                             # list known runs
```

Run data (checkpoints) lands in `FORGE_DATA_DIR` (default `./.forge_runs`).

---

## How the loop works

1. **Intake** — create + persist a `ProjectState` from the goal.
2. **Decompose** — produce the initial task graph (LLM, or the deterministic stub).
3. **Schedule** — find tasks whose dependencies are all `done`.
4. **Dispatch** — build a narrow `WorkerContext` and call the owning worker; ready
   tasks fan out concurrently via `asyncio`.
5. **Evaluate** — judge each result against its acceptance criteria → accept / revise
   / fail.
6. **Route backward** — on failure, decide whose problem it is and update the graph
   (Phase 1: block downstream tasks and log the suspected owner).
7. **Checkpoint** — persist after every mutation.
8. **Terminate** — stop when all tasks are `done`, or a guardrail fires (budget
   exhausted, stuck, retry thrash).

### Task lifecycle

```
pending ──(deps done)──▶ ready ──(dispatched)──▶ in_progress
   ▲                                                  │
   │                                                  ▼
needs_revision ◀──(eval: fixable)── [Manager evaluates]
                                       │        │
                               (eval: ok)│        │(dep broke)
                                       ▼        ▼
                                     done    blocked
                                                │
                       (max_attempts exceeded)  ▼
                                             failed
```

---

## Guardrails

A run can never burn unbounded tokens or spin forever:

- **Per-task `max_attempts`** (default 3) caps revision loops on a single task.
- **Global token budget** is a hard ceiling on the whole run.
- **Stuck detection** — no ready tasks and not all done → stop, don't spin.
- **Thrash detection** — many dispatches, zero completions → stop early.

---

## Testing

```bash
pytest            # full deterministic suite — no real LLM calls
ruff check .      # lint
mypy forge        # types
```

The suite covers the scheduler (deps, cycles, stuck/done), the store (atomic
save/load round-trip), guardrails (budget/stuck/thrash), the full engine loop
(linear completion, retry→fail with downstream blocking, concurrent dispatch,
resume from a half-finished checkpoint), and reasoning (decompose index→id mapping,
cycle rejection, spec slicing, JSON-repair retry).

---

## Reference job (the eventual target)

The pipeline's acceptance target (Phase 6) is an **AI video editor that removes
silences** — features: Ingest, Transcribe, Analyze, Edit engine, AI commands,
Export, wired by interface contracts and built in dependency waves. It is *not* built
in Phase 1; it keeps the task-graph and contract abstractions honest.

---

## Roadmap

- **Phase 2 — Plan agent:** replaces the stubbed `decompose` with a real worker that
  produces a structured spec (decisions + rationale + contracts) and a validated
  task DAG. The Manager already schedules whatever graph it returns.
- **Phase 3 — Research agent:** on-demand current-truth fetching, exposed as both a
  worker and a tool any agent can call.
- **Phase 4 — Build + subagent fan-out:** parallel feature subagents generate code
  against contracts in a sandbox; each self-tests.
- **Phase 5 — Test agent:** integration + acceptance verification, reporting failures
  back with cause hints.
- **Phase 6 — Integration + hardening:** full end-to-end run building the reference
  video editor.
