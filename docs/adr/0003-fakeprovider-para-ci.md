# ADR 0003: A scripted FakeProvider for tests and CI

- **Status:** accepted
- **Date:** 2026-11-28

## Context

Tests that call a real LLM are slow, cost money, need a secret in CI, and are not
deterministic: the same prompt can produce different tool calls. A failing test should mean
broken code, not an unlucky sample.

## Decision

`FakeProvider` (`agente/proveedores/fake.py`) implements the same `LLMProvider` interface as
the real providers, but follows a script. Each call returns the next step. A step is either a
fixed response or a function of the conversation so far, so a step can use ids that only exist
at run time, such as "book the first slot `consultar_disponibilidad` returned". Every push runs
the whole suite with it. A separate, manual workflow runs the evals against a real model
(Phase 5).

## What it does and does not prove

- **It proves the system around the model:** the loop, schema validation, guardrails,
  confirmation, proposals, persistence and streaming. Security scenarios are meaningful with it
  because the script *attempts* the bad action and the backend must refuse it.
- **It does not prove the model is good:** whether a real model picks the right tool, asks for
  the phone or keeps a friendly tone. Only real-model evals measure that, and their results are
  reported separately, failures included.

## Alternatives considered

- **Record and replay real responses (VCR-style).** Realistic, but recordings break whenever
  the prompt or a tool schema changes, and they hide the intent of each test.
- **Mock the SDK client.** Tests would depend on one provider's wire format. Translation to each
  SDK is tested separately (`tests/agente/test_proveedores.py`).

## Consequences

- CI is fast (about 15 s for the whole backend suite), free, offline and deterministic.
- A 100% pass rate with the fake model is a necessary condition, not a quality claim. The README
  says so.
- With `LLM_PROVIDER=fake` the public demo runs in an explicit "no model" mode instead of
  failing.
