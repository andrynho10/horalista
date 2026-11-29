# ADR 0010: MCP server for the business's staff, on the same tools and guardrails

- **Status:** accepted
- **Date:** 2026-11-29

## Context

The booking tools are useful outside the customer chat. A receptionist could ask Claude Desktop
"¿qué horas quedan el martes?" or "cancela la hora de Joaquín". MCP (Model Context Protocol) is
the standard way to offer tools to such a client. The client runs its own model and its own
tool loop. Our server only lists tools (`tools/list`) and runs them (`tools/call`).

The user on the other side is the business, not a customer. There is no chat conversation, no
customer phone bound to it, and no later customer message to wait for.

## Decision

- **One server per business, over stdio.** The client starts the process
  (`horalista-mcp --negocio <slug>`) and speaks JSON-RPC over stdin and stdout. The business
  comes from the configuration and is checked at start. It is never a tool argument, so the
  model cannot act on another business. Logs go to stderr, because stdout carries the protocol.
- **The same tools, through the same door.** The SDK's low-level `Server` publishes the
  schemas from `herramientas.catalogo`, and every call goes through `ejecutar_herramienta`.
  That covers Pydantic validation with `extra="forbid"`, the domain rules, savepoints, and
  errors as `codigo` plus `mensaje`. A refused call returns a tool result with `isError` and
  that message, not a protocol error, so the model can read it and correct itself.
- **Which tools.**
  - `read` tools are exposed.
  - `write` is only `crear_reserva`. `escalar_a_humano` is left out: here the user already is
    the staff, and there is no conversation to hand over.
  - `sensitive` tools (`cancelar_reserva`, `reprogramar_reserva`) run with
    `solo_propuestas_sensibles=True`. They are dry-run first, so a wrong id or phone is
    refused now. Then they become a pending `AccionPropuesta`, which a person approves in
    `/admin`, and approving re-validates every rule. Their description says so, so the model
    does not claim the change is done.
- **Confirmation without a conversation.** `confirmado=false` still runs the dry run and returns
  the summary. `confirmado=true` runs at once, because there is no later customer message to
  wait for. The MCP client asks its user before tool calls. The tool annotations
  (`readOnlyHint`, `destructiveHint`) only help it decide when. They are hints, not the
  guardrail.
- **One transaction per call.** It is committed when the call ends, and rolled back after an
  internal error. Bookings carry `origen=mcp`.

## Alternatives considered

- **The SDK's high-level `MCPServer` (FastMCP) with one decorated function per tool.** It
  infers schemas from function signatures. That would be a second definition of each tool that
  can drift from the agent's. The low-level `Server` takes the existing JSON Schemas as they
  are.
- **Streamable HTTP instead of stdio.** It suits a remote, multi-user server, but it needs
  authentication (OAuth) to be safe. stdio runs locally with the user's own configuration and
  needs no network port. It is future work if the panel's users ever want it remotely.
- **Letting MCP cancel or reschedule directly.** Faster for staff, but an injected document or
  a confused model could change bookings. The proposal costs one click in the panel.
- **The business as a tool argument.** One server could then serve every business, but it
  would trust the model with the most important boundary in the system.

## Consequences

- The chat agent and MCP cannot drift apart: a new tool or rule applies to both. A new
  chat-only tool must be added to `SOLO_CHAT`.
- MCP calls are not stored in `tool_call`, which is tied to an agent turn in a conversation.
  They are logged (`mcp_tool_call` with tool, result and latency). Their effects are visible
  in the data: bookings with `origen=mcp`, and proposals with no conversation.
- Anyone who can start the process with database access acts as that business. That is the
  same trust as the `.env` file. There is no per-user identity in MCP yet.
- `buscar_reservas_cliente` takes any phone here, because no conversation binds one. That is
  right for staff and wrong for a customer-facing MCP, which would need verification first.
