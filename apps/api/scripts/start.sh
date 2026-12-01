#!/bin/sh
# Container start (Docker Compose and Render): migrate, reload the demo data, serve.
# Reseeding on every start is deliberate for a public demo: each cold start begins clean.
set -e
alembic upgrade head
python -m horalista.seed.run
# Render assigns PORT; 8000 locally.
exec uvicorn horalista.main:app --host 0.0.0.0 --port "${PORT:-8000}"
