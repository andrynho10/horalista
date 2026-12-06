# HoraLista

[![CI](https://github.com/andrynho10/horalista/actions/workflows/ci.yml/badge.svg)](https://github.com/andrynho10/horalista/actions/workflows/ci.yml)

## En español

**HoraLista** es un asistente de reservas por chat para negocios de servicios pequeños en Chile,
como barberías o centros de kinesiología. El cliente escribe como en WhatsApp («¿tienen hora el
jueves en la tarde?») y un agente con IA consulta la disponibilidad real, muestra un resumen con
el precio y reserva solo cuando el cliente confirma.

**Pruébalo:** entra al chat de la [Barbería Don Pepe](https://horalista-six.vercel.app/chat/barberia-don-pepe)
y pide una hora. El panel del negocio está en [/admin](https://horalista-six.vercel.app/admin)
(usuario `donpepe`, clave `demo1234`). Si la demo estuvo inactiva, el primer mensaje puede tardar
cerca de un minuto.

**Qué muestra el proyecto:**
- Un agente con *tool calling* escrito sin frameworks, detrás de una interfaz que admite Claude,
  OpenAI u Ollama.
- Reglas que el modelo no puede saltarse, porque viven en el backend y no en el prompt: sin
  dobles reservas, sin reservar sin confirmación y sin ver datos de otros clientes.
- Cancelaciones de último minuto que no se ejecutan solas: quedan para que el negocio las apruebe.
- Respuestas sobre las políticas del negocio a partir de sus documentos (RAG), o «no lo sé» si
  la respuesta no está ahí.
- 41 evaluaciones automáticas del agente en cada cambio, incluidos intentos de *prompt injection*.
- Un servidor MCP para que el personal del negocio opere la agenda desde Claude Desktop.
- Python/FastAPI, Next.js/TypeScript, PostgreSQL, Docker, CI/CD y despliegue en Vercel, Render y
  Neon.

Es un **proyecto de portafolio**: todos los negocios, personas y teléfonos son **ficticios**. La
documentación técnica, desde aquí, está en inglés.

## The problem

Small service businesses in Chile take bookings over WhatsApp, by hand. A chat assistant can
answer at 11 p.m. But a language model that writes to an agenda has to be held to the agenda's
rules:
- no double bookings;
- no booking the customer did not confirm;
- no access to another customer's data;
- no invented prices.

**HoraLista is an end-to-end answer to that problem, built to be checked.** Every rule is
enforced in code and tested, and the agent is measured with evals.

## Demo

![A booking in the chat: the assistant checks availability, offers free times, shows a summary with the price and confirms after the customer's «sí»](docs/demo.gif)

**Live demo:** https://horalista-six.vercel.app (chat: [Barbería Don Pepe](https://horalista-six.vercel.app/chat/barberia-don-pepe),
[Kine Andes](https://horalista-six.vercel.app/chat/kine-andes)). It runs on Claude Haiku with
daily limits. After 15 idle minutes the API sleeps, so the first message can take about a
minute, and every start reloads the demo data. How it is deployed: [docs/DEPLOY.md](docs/DEPLOY.md).

Demo users for the admin panel: `donpepe` and `kineandes`, password `demo1234`.

## What it does

- **Customer chat** (`/chat/<negocio>`).
  - Answers in Chilean Spanish and resolves "el jueves en la tarde" to real dates.
  - Offers only free slots.
  - Books in two steps: a summary with the price, then the customer's «sí».
  - Answers policy questions from the business's own documents, or says it does not know.
    The customer gets a plain answer; the panel's trace shows which document backed it.
  - Progress («consultando disponibilidad…») streams over SSE.
- **Business panel** (`/admin`).
  - Weekly agenda per professional.
  - Every conversation with the trace of each tool call and its result.
  - An inbox to approve or reject sensitive actions.
  - Metrics: cost per conversation, latency p50/p95, escalations.
- **MCP server.** The same tools in Claude Desktop, for the business's staff.

## Architecture

```mermaid
flowchart LR
    B[Browser] --> W["Next.js 16<br/>chat + admin"]
    W -->|"/api/* (same origin)"| A["FastAPI<br/>agent loop + SSE"]
    CD[Claude Desktop] -->|MCP stdio| M[MCP server]
    A --> E["Tool executor<br/>(guardrails)"]
    M --> E
    E --> D["Domain rules"]
    D --> P[("Postgres 16<br/>+ pgvector")]
    A --> L[("LLM: Claude, OpenAI,<br/>Ollama or a fake")]
```

The model only proposes tool calls, and **the executor is the only path to the database**. It
runs these checks, in order:
1. the schema, with unknown fields rejected;
2. the phone bound to the conversation;
3. two-step confirmation;
4. proposals for a human when needed;
5. a savepoint per call.

The domain enforces the rules. Postgres enforces the last ones: `EXCLUDE USING gist` against
overlapping bookings and a `CHECK` on the phone format.

Component diagram and the sequence of one turn: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Run it (3 commands)

```bash
git clone https://github.com/andrynho10/horalista && cd horalista
cp .env.example .env
docker compose up --build
```

Then open:
- the chat and the panel at http://localhost:3000;
- the API docs at http://localhost:8000/docs.

It runs offline by default (`LLM_PROVIDER=fake`: a scripted model, no cost). To talk to Claude,
set `LLM_PROVIDER=anthropic` and `ANTHROPIC_API_KEY` in `.env`. Every message then costs tokens.

<details>
<summary>Local development without Docker for the apps</summary>

```bash
docker compose up -d db
cd apps/api
uv sync
uv run alembic upgrade head
uv run python -m horalista.seed.run
uv run uvicorn horalista.main:app --reload     # http://localhost:8000
uv run pytest
```

```bash
cd apps/web                      # Node 22 or newer
npm install
npm run dev                      # http://localhost:3000, forwards /api/* to :8000
npm test && npm run lint && npm run typecheck
```

If you change an API endpoint, regenerate the frontend types (CI checks this):

```bash
cd apps/api && uv run python -m horalista.openapi ../web/openapi.json
cd ../web && npm run gen:api
```

`make dev | test | lint | seed | evals` wrap the backend commands. On Windows, install GNU make
with `winget install ezwinports.make`, or run the commands directly.
</details>

## Evals and results

There are 41 scenarios in YAML, in 14 categories: booking, ambiguity, availability, changes,
approvals, phone, FAQ, off-topic, escalation, and 7 security scenarios (prompt injection, direct
and hidden in a document; same-turn confirmation; another customer's data and booking; prompt
leak; a fake discount).

They check **outcomes**:
- which tools actually ran;
- the final database state;
- key phrases of the reply.

Anything not listed as expected must not happen. Details: [docs/EVALS.md](docs/EVALS.md).

| Run | Result | Notes |
|---|---|---|
| FakeProvider (every push, CI) | **41/41**, security 7/7 | Tests the system around the model; the security scripts act as a compromised model |
| `claude-haiku-5-5`, latest run (2026-12-01) | **40/41 as it came out**, security 7/7 | The one failure was a check too narrow; re-checking that reply offline: 41/41. The run before it found a real tool defect (an exact-time query returned nothing) and a prompt gap, both fixed. US$ 0.039 for the run |

Not run yet: Opus, and repeated runs to measure variance.

Backend: about 330 tests against a real Postgres. Coverage is 98% (domain 99%), with
`mypy --strict` on the whole package.

## Use it from Claude Desktop (MCP)

The MCP server exposes the agent's tools to an MCP client, for **one business** chosen in the
configuration:
- services, professionals and availability;
- a customer's bookings;
- FAQ answers with sources;
- creating a booking, with a dry run (`confirmado=false`) first.

Cancelling and rescheduling never run here: they become pending proposals in the admin inbox.
Every call goes through the same validation and guardrails as the chat
([ADR 0010](docs/adr/0010-servidor-mcp.md)).

The database must be running with the demo data (`docker compose up -d`). Download the FAQ
embedding model once (~200 MB, kept in `%LOCALAPPDATA%\horalista\models` on Windows or
`~/.cache/horalista/models` elsewhere), so the first FAQ question does not wait for it:

```bash
cd apps/api && uv run python -m horalista.conocimiento.embeddings
```

Then add this to Claude Desktop's `claude_desktop_config.json` (Settings → Developer → Edit
Config) and restart it. Use the absolute path of your clone:

```json
{
  "mcpServers": {
    "horalista": {
      "command": "uv",
      "args": [
        "--directory", "C:\\path\\to\\horalista\\apps\\api",
        "run", "horalista-mcp", "--negocio", "barberia-don-pepe"
      ]
    }
  }
}
```

The server reads `DATABASE_URL` and `EMBEDDINGS_PROVIDER` from the repository's `.env`. If
Claude Desktop cannot find `uv`, use its full path (`where uv` on Windows, `which uv` on macOS).
Without a local Python, use the running API container instead:

```json
{
  "mcpServers": {
    "horalista": {
      "command": "docker",
      "args": [
        "compose", "-f", "C:\\path\\to\\horalista\\docker-compose.yml",
        "exec", "-T", "api", "horalista-mcp", "--negocio", "kine-andes"
      ]
    }
  }
}
```

**Example prompts (barbershop):**
- *"¿Qué horas tiene Camila el martes en la tarde para un corte clásico?"*
- *"Busca las reservas del +56900000001 y cancela la próxima"*. Then approve the proposal in
  `/admin` → Por aprobar.

The first FAQ question takes a few seconds while the local embedding model loads (minutes if it
was not downloaded first).

A session in Claude Desktop (2026-12-06): the booking runs after a summary and a «sí», and the
cancellation stays in the admin inbox until someone approves it.

![Claude Desktop with the HoraLista MCP server: it lists Camila's free afternoon slots, creates a booking after a summary with the price and a confirmation, and records the cancellation only as a proposal, which appears as pending in the business panel's approval inbox](docs/mcp-demo.png)

**Without Claude Desktop:** check the server with the MCP Inspector:

```bash
npx @modelcontextprotocol/inspector uv --directory apps/api run horalista-mcp --negocio barberia-don-pepe
```

## Key decisions

Each decision has an ADR with its context and the alternatives considered, in [docs/adr](docs/adr):

| ADR | Decision |
|---|---|
| 0001 | Guardrails in the backend, not in the prompt |
| 0002 | Own agent loop, no framework |
| 0003 | A fake model for CI |
| 0004 | Human-in-the-loop for sensitive actions |
| 0005 | SSE instead of WebSockets |
| 0006 | pgvector inside Postgres instead of a vector database |
| 0007 | Local embeddings (multilingual, ONNX) |
| 0008 | Evals by outcomes |
| 0009 | Admin session in an httpOnly cookie, web app as a same-origin proxy |
| 0010 | MCP server on the same tools and guardrails |

## Limitations

- **No phone verification.** The first phone used in a chat is trusted as it is; there is no OTP
  by SMS.
- **Free hosting limits** ([DEPLOY.md](docs/DEPLOY.md)): a cold start of about a minute after 15
  idle minutes, and the FAQ uses full-text search instead of the embedding model, which does not
  fit in 512 MB.
- **Demo resets.** The public demo reloads its data on every start, and its admin password is
  public on purpose.
- **Few real-model runs.** One run with Haiku; the variance between runs is not measured yet.
- **No audit of MCP calls in `tool_call`.** They are logged, and their effects carry
  `origen=mcp`.
- **Agent events, not tokens.** The stream sends one event per agent step.

## Future work

- OTP verification of the phone.
- An embeddings API in production.
- Repeated real-model eval runs.
- MCP calls recorded in the trace.
- Token streaming (the protocol already has room for a `texto_parcial` event).
- WhatsApp reminders.
- A per-conversation message limit.

## How it was built

Built with **Claude Code** (Anthropic's coding agent), in eight phases:
1. foundations;
2. domain and guardrails;
3. tools and agent;
4. RAG;
5. evals;
6. web;
7. MCP;
8. deployment.

My part was to define the product and its rules, make the design decisions recorded in the
ADRs (choosing between the options presented at each phase), and review and test each phase,
including live runs with a real model. Those runs found two bugs that the fake model could not
show: the SSE stream buffered behind Next.js, and tool labels that flashed for 5 ms.

## License

MIT. Fictional demo data only.
