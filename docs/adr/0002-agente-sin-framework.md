# ADR 0002: A hand-written agent loop, no agent framework

- **Status:** accepted
- **Date:** 2026-11-28

## Context

The agent has to call tools, respect a step limit and a timeout, feed tool errors back to the
model, and stop for human approval. It also has to record a trace of every step. The same loop
must work with Claude, OpenAI, Ollama and a scripted fake model. Frameworks such as LangChain,
LlamaIndex agents or provider tool runners offer this out of the box.

## Decision

The loop is plain Python in `horalista/agente/loop.py`: about 150 lines and one `for` over at
most `max_pasos` model calls. It speaks only our own types (`agente/tipos.py`). Small adapters in
`agente/proveedores/` translate those types to each SDK.

## Alternatives considered

- **LangChain / LlamaIndex agents.** They are fast to start with, but they add a large
  dependency whose abstractions change often. Guardrails such as the confirmation step, phone
  binding and proposals would sit in framework callbacks, far from the code that enforces them.
  Explaining "what happens between the model and the database" means explaining the framework.
- **The Anthropic SDK tool runner.** It is a good fit for a Claude-only agent. Here it would tie
  the loop to one provider and to a beta API, and the OpenAI/Ollama paths would still need
  their own loop.

## Consequences

- Every step is visible and testable. The tests drive the real loop with `FakeProvider` and
  check step limits, timeouts, refusals and provider errors.
- Switching providers is an environment variable. The loop has no `import anthropic`.
- We own the features frameworks give for free: parallel tool execution (we run calls one at a
  time because one DB session is not concurrency-safe), streaming tokens, retries beyond what
  the SDKs already do, and memory beyond the last N turns. If they are needed, they are added
  as code we can read.
- Provider-specific details must be handled explicitly. Example: Claude's thinking blocks must
  be replayed unchanged, so each assistant message keeps the provider's raw content in
  `Mensaje.crudo`.
