"""The Manager: orchestration engine (deterministic) + reasoning (LLM).

The engine owns scheduling, dispatch, budgets, checkpointing, and termination.
Reasoning makes the judgment calls (decompose, evaluate, route). The engine
*calls* reasoning; reasoning never touches persistence, scheduling, or budgets.
"""
