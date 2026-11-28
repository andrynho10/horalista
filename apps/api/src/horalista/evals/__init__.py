"""Evals: whole conversations against the real database, scored on outcomes.

A test checks a piece of code. An eval checks what the agent *does* in a scenario: which tools it
called, what changed in the database and what it told the customer. The same scenario runs with
the scripted FakeProvider (free, deterministic: it tests the system around the model) or with a
real model (it measures that model). See docs/EVALS.md.

Run: `uv run python -m horalista.evals --help`.
"""
