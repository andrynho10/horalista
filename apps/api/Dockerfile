FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first (cached layer), then the source code.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# Bake the embedding model into the image (~220 MB) so the container starts without a download.
# Same name as MODELO_LOCAL in horalista/conocimiento/embeddings.py. Readable by everyone: the
# app runs as an unprivileged user (below).
ENV FASTEMBED_CACHE_PATH=/opt/models HF_HUB_DISABLE_SYMLINKS_WARNING=1
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2')" \
    && chmod -R a+rX /opt/models

COPY . .
RUN uv sync --locked --no-dev && chmod +x scripts/start.sh

# Unprivileged user: a bug in the app cannot change the installed code or the baked model.
RUN useradd --system --uid 10001 app
USER app

EXPOSE 8000
CMD ["./scripts/start.sh"]
