"""Workers: anything the Manager dispatches to.

Every agent (the Phase 1 stub, and later Plan/Research/Build/Test) implements
the same ``Worker`` protocol, so the Manager treats them uniformly.
"""
