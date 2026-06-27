"""Shared state — the spine of the system.

Three parts live together (Spec §4): the task graph, the living spec document,
and (later) the repo/filesystem. Workers read a narrow slice; the Manager owns
the whole.
"""
