# ADR 0004: Human-in-the-loop for sensitive actions, confirmation for every change

- **Status:** accepted
- **Date:** 2026-11-28

## Context

Some agenda changes are costly for the business: a cancellation a few hours before the
appointment, or one customer holding many slots. Separately, an agent can misunderstand and act
before the customer said yes. A prompt rule ("always confirm") does not guarantee either.

## Decision

Three mechanisms, all deterministic and outside the prompt:

1. **Proposals instead of actions.** When a domain rule says a valid request needs a human, the
   domain raises `RequiereAprobacion` instead of executing. Current rules: cancelling or
   rescheduling with less than 24 h notice, and a third future booking. The tool executor
   stores an `AccionPropuesta` in state `pendiente`. An administrator approves or rejects it.
   Approving re-runs the domain function and checks every hard rule again, because the slot may
   have been taken while the proposal waited.
2. **Two-step confirmation.** Creating, rescheduling and cancelling first run as a dry run with
   `confirmado=false`. Every rule is checked inside a savepoint that is rolled back, and the
   model gets a summary with service, professional, time and price. The call with
   `confirmado=true` runs only if it carries exactly the same data **and** a later customer turn
   exists, i.e. the customer has had the chance to answer. The model cannot ask and answer its
   own question in one turn.
3. **Proposal-only channels.** On the MCP server, tools marked `sensitive` (cancel, reschedule)
   always become proposals.

## Alternatives considered

- **Ask for approval in the prompt only.** Not enforceable and not testable.
- **Block sensitive actions outright.** This is safe but useless for the business: a late
  cancellation is legitimate and needs a decision, not a wall.
- **Confirmation by keyword matching ("sí", "dale").** Fragile with informal Chilean Spanish.
  The turn-boundary rule does not need to understand the reply: the model decides whether the
  reply is a yes, and the backend guarantees that a reply exists.

## Consequences

- No change to the agenda can happen in the same model turn in which it was first proposed.
- "Booked" in the chat always means booked: the API commits before streaming the final message.
- One pending confirmation per conversation: a new summary replaces the previous one. This is
  intended, because when the customer changes their mind, the last summary is the one that counts.
- Admins need a queue of proposals (Phase 6 panel).
