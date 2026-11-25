# HoraLista

> **Resumen (ES):** HoraLista es un asistente conversacional de reservas para negocios de
> servicios pequeños en Chile (barberías, kinesiología, etc.). Es un **proyecto de portafolio**:
> todos los negocios, personas y teléfonos son **ficticios**.

**Status: work in progress (Phase 1 of 8: foundations).** This README will be completed in
the final phase with architecture, eval results and deployment links.

## What exists today

- Monorepo: `apps/api` (FastAPI, Python 3.12). `apps/web` arrives in Phase 6.
- PostgreSQL 16 + pgvector via Docker Compose.
- Domain schema with Alembic migrations, including a database-level guarantee against
  double bookings (`EXCLUDE USING gist`).
- Two fictional demo businesses: *Barbería Don Pepe* (Providencia) and *Kine Andes* (Ñuñoa).
- CI: ruff, mypy `--strict`, pytest against a real Postgres, and a migrations-vs-models check.

## Run it

```bash
cp .env.example .env
docker compose up --build        # API on http://localhost:8000/health and /docs
```

Local development without Docker for the API (Postgres still in Docker):

```bash
docker compose up -d db
cd apps/api
uv sync
uv run alembic upgrade head
uv run python -m horalista.seed.run
uv run uvicorn horalista.main:app --reload
uv run pytest
```

`make dev | test | lint | seed` wrap these commands. On Windows, install GNU make with
`winget install ezwinports.make` (or run the `uv` commands directly).

## License

MIT. Fictional demo data only.
