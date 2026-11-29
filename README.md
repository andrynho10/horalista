# HoraLista

> **Resumen (ES):** HoraLista es un asistente conversacional de reservas para negocios de
> servicios pequeños en Chile (barberías, kinesiología, etc.). Es un **proyecto de portafolio**:
> todos los negocios, personas y teléfonos son **ficticios**.

**Status: work in progress (Phase 7 of 8: MCP server).** This README will be completed in the
final phase with architecture, eval results and deployment links.

## What exists today

- `apps/api`: FastAPI (Python 3.12). Booking domain with guardrails in the backend, an agent
  loop with tool calling (Claude, OpenAI-compatible, Ollama, or an offline fake), FAQ retrieval
  with pgvector, and 41 eval scenarios (see [docs/EVALS.md](docs/EVALS.md)).
- `apps/web`: Next.js 16 (App Router, strict TypeScript, Tailwind).
  - `/chat/[negocio]`: the customer chat, streamed over SSE.
  - `/admin`: the business panel. It has a weekly agenda per professional, conversations with
    the full trace of every tool call, approval of pending actions, and metrics.
  - TypeScript types are generated from the API's OpenAPI schema.
- An MCP server (stdio, official Python SDK) that gives the business's staff the same booking
  tools in Claude Desktop or any MCP client. Cancelling and rescheduling only create proposals
  that the business approves in `/admin`.
- PostgreSQL 16 + pgvector via Docker Compose.
- Two fictional demo businesses: *Barbería Don Pepe* (Providencia) and *Kine Andes* (Ñuñoa).
  Admin demo users: `donpepe` and `kineandes`, password `demo1234`.
- CI: ruff, mypy `--strict`, pytest against a real Postgres, migrations-vs-models check, evals
  with the fake model, and for the web app: types in sync with the API, tsc, ESLint, Vitest
  and a production build.
- Design decisions: [docs/adr](docs/adr).

## Run it

```bash
cp .env.example .env
docker compose up --build        # web on http://localhost:3000, API on http://localhost:8000/docs
```

By default the chat runs with `LLM_PROVIDER=fake` (no model, no cost). To talk to a real
model, set `LLM_PROVIDER` and its API key in `.env`.

Local development without Docker for the apps (Postgres still in Docker):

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
with `winget install ezwinports.make` (or run the commands directly).

## Use it from Claude Desktop (MCP)

The MCP server exposes the agent's tools to an MCP client, for **one business** chosen in the
configuration: services, professionals, availability, a customer's bookings, FAQ answers with
sources, and creating a booking (a dry run with `confirmado=false` first). Cancelling and
rescheduling never run here: they become pending proposals in the admin inbox. Every call goes
through the same validation and guardrails as the chat ([ADR 0010](docs/adr/0010-servidor-mcp.md)).

The database must be running with the demo data (`docker compose up -d`). Then add this to
Claude Desktop's `claude_desktop_config.json` (Settings → Developer → Edit Config) and restart
it. Use the absolute path of your clone:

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

With the barbershop, try *"¿Qué horas tiene Camila el martes en la tarde para un corte
clásico?"* or *"Busca las reservas del +56900000001 y cancela la próxima"*, then approve the
proposal in `/admin` → Por aprobar. The first FAQ question takes a few seconds while the local
embedding model loads. To check the server without Claude Desktop, use the MCP Inspector:
`npx @modelcontextprotocol/inspector uv --directory apps/api run horalista-mcp --negocio
barberia-don-pepe`.

## License

MIT. Fictional demo data only.
