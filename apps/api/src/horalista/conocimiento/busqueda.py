"""Find the chunks of a business's documents that answer a question.

- With an embedder: cosine similarity between the question's vector and each chunk's vector,
  keeping only chunks above the model's threshold. Nothing above it = "no sé". That threshold
  is what lets the agent refuse instead of answering from a loosely related chunk.
- Without one (or if no chunk was embedded with that model): Postgres full-text search in
  Spanish, matching any of the question's words.

Always scoped by `negocio_id`: one business never sees another's documents.
"""

from dataclasses import dataclass

from sqlalchemy import Text, cast, func, select
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.conocimiento.embeddings import Embedder
from horalista.models import Documento, Fragmento

MAX_RESULTADOS = 3


@dataclass(frozen=True)
class Resultado:
    fuente: str  # file name, e.g. "politicas.md"
    seccion: str
    contenido: str
    puntaje: float  # cosine similarity (vectors) or ts_rank (full text); higher = better
    metodo: str  # "vector" | "texto"

    @property
    def cita(self) -> str:
        return f"{self.fuente} > {self.seccion}" if self.seccion else self.fuente


async def buscar_fragmentos(
    session: AsyncSession,
    *,
    negocio_id: int,
    pregunta: str,
    embedder: Embedder | None,
    limite: int = MAX_RESULTADOS,
) -> list[Resultado]:
    if embedder is not None:
        candidatos = await _por_vector(session, negocio_id, pregunta, embedder, limite)
        if candidatos is not None:
            return [r for r in candidatos if r.puntaje >= embedder.umbral]
    return await _por_texto(session, negocio_id, pregunta, limite)


async def _por_vector(
    session: AsyncSession, negocio_id: int, pregunta: str, embedder: Embedder, limite: int
) -> list[Resultado] | None:
    """Top chunks by similarity, unfiltered. None if this business has no vectors from this
    model (e.g. documents loaded with embeddings disabled): the caller then uses full text."""
    [vector] = await embedder.vectorizar([pregunta])
    # pgvector's <=> is cosine distance (1 - similarity).
    similitud = (1 - Fragmento.embedding.cosine_distance(vector)).label("similitud")
    filas = (
        await session.execute(
            select(Documento.fuente, Fragmento.seccion, Fragmento.contenido, similitud)
            .join(Fragmento.documento)
            .where(
                Documento.negocio_id == negocio_id,
                Fragmento.embedding_modelo == embedder.modelo,
            )
            .order_by(similitud.desc())
            .limit(limite)
        )
    ).all()
    if not filas:
        return None
    return [
        Resultado(f.fuente, f.seccion, f.contenido, float(f.similitud), "vector") for f in filas
    ]


async def _por_texto(
    session: AsyncSession, negocio_id: int, pregunta: str, limite: int
) -> list[Resultado]:
    # plainto_tsquery ANDs every word ("pagar & tarjeta"); a customer question rarely shares
    # all its words with the answer, so turn it into an OR and let ts_rank order the matches.
    consulta = cast(
        func.replace(cast(func.plainto_tsquery("spanish", pregunta), Text), "&", "|"), TSQUERY
    )
    rango = func.ts_rank(Fragmento.tsv, consulta).label("rango")
    filas = (
        await session.execute(
            select(Documento.fuente, Fragmento.seccion, Fragmento.contenido, rango)
            .join(Fragmento.documento)
            .where(Documento.negocio_id == negocio_id, Fragmento.tsv.op("@@")(consulta))
            .order_by(rango.desc(), Fragmento.id)
            .limit(limite)
        )
    ).all()
    return [Resultado(f.fuente, f.seccion, f.contenido, float(f.rango), "texto") for f in filas]
