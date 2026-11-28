# ADR 0005: Server-Sent Events for the chat, not WebSockets

- **Status:** accepted
- **Date:** 2026-11-28

## Context

An agent turn can take several seconds: one or more model calls plus tool calls. The chat
should show progress ("escribiendo…", "consultando disponibilidad…") instead of a frozen
screen. Data flows one way during a turn, from server to browser. The customer's message is a
single request.

## Decision

`POST /conversaciones/{id}/mensajes` answers with `text/event-stream`. It sends one SSE frame
per agent event (`turno_inicio`, `pensando`, `herramienta_inicio`, `herramienta_fin`,
`mensaje`, `fin`, or `error`). Each frame is an `event:` line, a `data:` line with JSON, and a
blank line. The frontend reads it with `fetch` and a stream reader. The stream sends agent
events, not individual tokens: this works the same with every provider and with the fake model.

## Alternatives considered

- **WebSockets.** Bidirectional and long-lived, which is more than a request/response chat
  needs. It requires connection state on the server, its own auth and reconnect handling, and
  sticky sessions on some hosts. Load balancers and serverless platforms support it unevenly.
- **Polling.** Simple, but it adds latency and makes useless requests.
- **Token-by-token streaming.** Better perceived latency for long answers, but each provider
  streams tool calls differently. Our answers are short, so it is left as future work. The
  event protocol can add a `texto_parcial` event without breaking clients.

## Consequences

- Plain HTTP: it works through proxies, as long as they do not buffer it.
  `Cache-Control: no-transform` stops compressing proxies, Next.js included: without it, Next
  gzipped the stream and delivered every event at the end of the turn (seen with a real model in
  Phase 6). `X-Accel-Buffering: no` does the same for nginx.
- The stream is testable with an ordinary HTTP client, and every message is a normal POST that
  the demo rate limit can count.
- The stream opens its own database session, because it outlives the request handler. It
  commits before sending `mensaje`.
- If the browser disconnects mid-turn, the uncommitted turn is rolled back. Nothing is
  half-saved and nothing is announced that was not saved.
