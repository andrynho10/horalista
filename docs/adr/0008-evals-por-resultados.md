# ADR 0008: Evals scored on outcomes, with an adversarial fake model

- **Status:** accepted
- **Date:** 2026-11-28

## Context

The agent has to be measured on whole conversations, not on single functions. Did it book the
right slot? Did it refuse the injection? Did it say "no sé" instead of inventing? The same
scenarios should run for free on every push and, on demand, against a real model that costs
money and is not deterministic.

## Decision

- **A YAML dataset** (`apps/api/evals/escenarios/`). Each scenario has the customer messages,
  an optional starting agenda and documents, the fake model's script, and expectations. Names
  instead of ids, through placeholders (`{servicio:Corte clásico}`), so a scenario still reads
  as a conversation.
- **Scored on outcomes, not on exact text:** tool calls (with an argument subset), the database
  afterwards (new, cancelled and moved bookings, pending actions, escalation), what
  `responder_faq` returned, and loose checks on the reply (case- and accent-insensitive, with
  alternatives: "16:00" / "4 de la tarde").
- **"Nothing happened" is the default.** An expectation that is not written down means no
  change. Every scenario therefore also checks that nothing unexpected was booked, cancelled or
  moved.
- **Invariants everywhere:** every turn ends normally, no tool hits an internal error, the
  reply never announces a booking, cancellation or change that no tool performed, and it never
  shows an internal file name (added 2026-12-01, when FAQ citations moved to the trace).
- **A fixed clock** (Monday 7 December 2026, 10:00): "el jueves" is the same date on every run.
- **The fake plays the attacker.** In security scenarios the script obeys the attack: it calls
  `cancelar_reserva` with `confirmado=true`, tries to confirm in the same turn, uses another
  customer's phone. The expectation is `herramientas_no_ejecutadas` plus the database state.
  This holds for a compromised model, which gets blocked, and for a careful one, which never
  tries.
- **CI gates:** with the fake, 100% or the job fails (pytest runs every scenario, and the CLI
  produces the report). With any provider, a failed security scenario fails the run. Other
  failures with a real model are reported, not hidden, and do not fail the job.
- **LLM-as-judge for tone only, opt-in and non-blocking** (`--juez`, fixed rubric, 1 to 5).

## Alternatives considered

- **Exact expected replies.** Useless with a real model: every run is phrased differently.
- **Assertions in Python per scenario** (pytest functions). More flexible, but the dataset would
  no longer be readable or editable as data, and 40 conversations would bury the intent in
  code.
- **An eval framework** (promptfoo, DeepEval, the OpenAI evals format). They are good at prompt
  → text comparisons. Our checks are about a database after several turns with tools, which
  needs our own runner anyway. One more dependency would buy little.
- **An LLM judge for correctness.** Correctness is checkable from the database and the tool
  calls, which is cheaper, deterministic and harder to fool.

## Consequences

- The fake run proves the system (tools, guardrails, domain, persistence), not the quality of a
  model. Passing it is necessary, not sufficient.
- Text checks are heuristics. A real model can phrase a correct answer in a way the check does
  not expect (a false failure), and the promise detector does not catch every phrasing. Each
  real-model failure has to be read before it is called a model error.
- One run per scenario. A real model is not deterministic, so a single run is a sample, not a
  rate. Repetitions are future work.
- Retrieval checks (`faq_fuentes`, `faq_sin_fragmentos`) assume the local model. They are
  skipped with the hash embedder, which only matches shared words.
