"""Load Markdown documents into the knowledge base (Documento + Fragmento rows with vectors).

Idempotent per (business, file): loading a file again replaces its previous version, so
editing a document and re-running the seed never leaves stale chunks behind.
"""

import asyncio
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.conocimiento.embeddings import Embedder
from horalista.conocimiento.fragmentar import fragmentar_markdown
from horalista.models import Documento, Fragmento


async def ingerir_documento(
    session: AsyncSession,
    *,
    negocio_id: int,
    fuente: str,
    markdown: str,
    embedder: Embedder | None,
) -> Documento:
    await session.execute(
        delete(Documento).where(Documento.negocio_id == negocio_id, Documento.fuente == fuente)
    )
    parseado = fragmentar_markdown(markdown, titulo_por_defecto=Path(fuente).stem)
    textos = [s.para_indexar for s in parseado.secciones]
    vectores = await embedder.vectorizar(textos) if embedder and textos else None

    documento = Documento(
        negocio_id=negocio_id, titulo=parseado.titulo, fuente=fuente, contenido=markdown
    )
    documento.fragmentos = [
        Fragmento(
            orden=i,
            seccion=seccion.titulo,
            contenido=texto,
            embedding=vectores[i] if vectores else None,
            embedding_modelo=embedder.modelo if vectores and embedder else None,
        )
        for i, (seccion, texto) in enumerate(zip(parseado.secciones, textos, strict=True))
    ]
    session.add(documento)
    await session.flush()
    return documento


async def ingerir_directorio(
    session: AsyncSession, *, negocio_id: int, directorio: Path, embedder: Embedder | None
) -> list[Documento]:
    """Every `*.md` file in the folder, in name order (deterministic chunk ids)."""
    archivos = await asyncio.to_thread(_leer_markdown, directorio)
    return [
        await ingerir_documento(
            session, negocio_id=negocio_id, fuente=nombre, markdown=texto, embedder=embedder
        )
        for nombre, texto in archivos
    ]


def _leer_markdown(directorio: Path) -> list[tuple[str, str]]:
    return [(a.name, a.read_text(encoding="utf-8")) for a in sorted(directorio.glob("*.md"))]
