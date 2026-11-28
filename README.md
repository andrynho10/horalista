# HoraLista

> **Resumen (ES):** HoraLista es un asistente conversacional de reservas para negocios de
> servicios pequeños en Chile (barberías, kinesiología, etc.). Es un **proyecto de portafolio**:
> todos los negocios, personas y teléfonos son **ficticios**.

**Status: work in progress (Phase 6 of 8: web app).** This README will be completed in the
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

## License

MIT. Fictional demo data only.
