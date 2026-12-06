"""Text embeddings: turn a text into a vector so that texts with similar meaning end up close.

Two implementations behind one protocol:
- `EmbedderLocal`: a small multilingual model run on CPU with ONNX (fastembed). No API key, no
  cost per call, works offline (see docs/adr/0007-embeddings-locales.md).
- `EmbedderHash`: NOT semantic. Hashes words into a vector, so it only matches shared words.
  Deterministic and instant: for tests and offline runs where downloading a model is not wanted.

Run `python -m horalista.conocimiento.embeddings` to download the local model ahead of time
(the Dockerfile does it at build time). It is stored in `directorio_modelos()`.
"""

import asyncio
import hashlib
import math
import os
import re
import threading
import unicodedata
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from horalista.models.conocimiento import DIMENSIONES_EMBEDDING

if TYPE_CHECKING:
    from fastembed import TextEmbedding

    from horalista.config import Settings

MODELO_LOCAL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


def directorio_modelos() -> Path:
    """Where the local model (~200 MB) is downloaded and kept.

    `FASTEMBED_CACHE_PATH` wins (the Docker image and CI set it). Otherwise a per-user cache
    folder. Not fastembed's default, the OS temp folder: Windows cleans it, and then the first
    FAQ question silently downloads the model again (seen with the MCP server in Claude Desktop).
    """
    if ruta := os.environ.get("FASTEMBED_CACHE_PATH"):
        return Path(ruta)
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "horalista" / "models"


class Embedder(Protocol):
    @property
    def modelo(self) -> str: ...

    @property
    def umbral(self) -> float:
        """Minimum cosine similarity for a chunk to count as relevant. Model-specific: each
        model spreads similarities differently, so it is calibrated per model with tests."""
        ...

    async def vectorizar(self, textos: Sequence[str]) -> list[list[float]]: ...


class EmbedderLocal:
    # Calibrated in tests/conocimiento/test_modelo_local.py against the demo documents.
    umbral = 0.35

    def __init__(self, modelo: str = MODELO_LOCAL) -> None:
        self._nombre = modelo
        self._modelo: TextEmbedding | None = None
        self._lock = threading.Lock()

    @property
    def modelo(self) -> str:
        return self._nombre

    def _cargar(self) -> "TextEmbedding":
        # Lazy: loading takes a few seconds and ~300 MB of RAM; only pay it when first needed.
        with self._lock:
            if self._modelo is None:
                from fastembed import TextEmbedding

                self._modelo = TextEmbedding(self._nombre, cache_dir=str(directorio_modelos()))
            return self._modelo

    def _vectorizar(self, textos: Sequence[str]) -> list[list[float]]:
        # This model does not return unit vectors; normalising makes dot product == cosine.
        return [_normalizar([float(x) for x in v]) for v in self._cargar().embed(list(textos))]

    async def vectorizar(self, textos: Sequence[str]) -> list[list[float]]:
        # CPU-bound: run it in a thread so the event loop keeps serving other requests.
        return await asyncio.to_thread(self._vectorizar, textos)


def _normalizar(vector: list[float]) -> list[float]:
    norma = math.sqrt(sum(x * x for x in vector)) or 1.0
    return [x / norma for x in vector]


def _tokens(texto: str) -> list[str]:
    sin_tildes = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
    # Crude stemming (first 5 letters) so "cancelar" and "cancelación" share a token.
    return [p[:5] for p in re.findall(r"[a-z0-9]+", sin_tildes) if len(p) > 2]


class EmbedderHash:
    modelo = "hash-bow-v1"
    umbral = 0.3

    def _vector(self, texto: str) -> list[float]:
        vector = [0.0] * DIMENSIONES_EMBEDDING
        for token in _tokens(texto):
            digest = hashlib.md5(token.encode(), usedforsecurity=False).digest()
            vector[int.from_bytes(digest[:4], "big") % DIMENSIONES_EMBEDDING] += 1.0
        return _normalizar(vector)

    async def vectorizar(self, textos: Sequence[str]) -> list[list[float]]:
        return [self._vector(t) for t in textos]


def crear_embedder(settings: "Settings") -> Embedder | None:
    """None = no embeddings: search falls back to Postgres full-text search."""
    match settings.embeddings_provider:
        case "local":
            return EmbedderLocal()
        case "hash":
            return EmbedderHash()
        case "none":
            return None


if __name__ == "__main__":
    asyncio.run(EmbedderLocal().vectorizar(["precalentar"]))
    print(f"Model ready: {MODELO_LOCAL} in {directorio_modelos()}")
