"""Retrieval over the knowledge base. Uses EmbedderHash (word overlap, deterministic) so these
tests check the pipeline (ingest, scope, threshold, fallback), not the model's quality: that is
tests/conocimiento/test_modelo_local.py."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.config import Settings
from horalista.conocimiento.busqueda import Resultado, buscar_fragmentos
from horalista.conocimiento.embeddings import EmbedderHash, crear_embedder
from horalista.conocimiento.ingesta import ingerir_documento
from horalista.models import Documento, Fragmento, Negocio

POLITICAS = """# Políticas

## Formas de pago
Aceptamos efectivo, tarjetas de débito y crédito.

## Teñido
No hacemos teñido ni decoloración.

## Cancelaciones
Puedes cancelar hasta 24 horas antes.
"""


async def _negocio(session: AsyncSession, slug: str) -> Negocio:
    negocio = Negocio(
        slug=slug, nombre=slug, rubro="test", direccion="x", comuna="x", telefono="+56900000999"
    )
    session.add(negocio)
    await session.flush()
    return negocio


@pytest.fixture
async def negocio(session: AsyncSession) -> Negocio:
    negocio = await _negocio(session, "con-faq")
    await ingerir_documento(
        session,
        negocio_id=negocio.id,
        fuente="politicas.md",
        markdown=POLITICAS,
        embedder=EmbedderHash(),
    )
    return negocio


async def _buscar(
    session: AsyncSession, negocio: Negocio, pregunta: str, embedder: EmbedderHash | None
) -> list[Resultado]:
    return await buscar_fragmentos(
        session, negocio_id=negocio.id, pregunta=pregunta, embedder=embedder
    )


async def test_ingest_stores_one_chunk_per_section_with_vectors(
    session: AsyncSession, negocio: Negocio
) -> None:
    fragmentos = list(
        await session.scalars(
            select(Fragmento).join(Fragmento.documento).where(Documento.negocio_id == negocio.id)
        )
    )

    assert [f.seccion for f in fragmentos] == ["Formas de pago", "Teñido", "Cancelaciones"]
    assert all(f.embedding is not None and len(f.embedding) == 384 for f in fragmentos)
    assert {f.embedding_modelo for f in fragmentos} == {"hash-bow-v1"}


async def test_vector_search_returns_the_matching_section_with_its_citation(
    session: AsyncSession, negocio: Negocio
) -> None:
    [mejor, *_] = await _buscar(session, negocio, "¿Aceptan tarjetas de crédito?", EmbedderHash())

    assert mejor.seccion == "Formas de pago"
    assert mejor.cita == "politicas.md > Formas de pago"
    assert mejor.metodo == "vector"
    assert "débito" in mejor.contenido


async def test_nothing_above_the_threshold_means_no_answer(
    session: AsyncSession, negocio: Negocio
) -> None:
    # This is what lets the agent say "no sé" instead of answering from an unrelated chunk.
    assert await _buscar(session, negocio, "¿Cuál es la capital de Francia?", EmbedderHash()) == []


async def test_search_never_crosses_businesses(session: AsyncSession, negocio: Negocio) -> None:
    otro = await _negocio(session, "sin-faq")

    assert await _buscar(session, otro, "¿Aceptan tarjetas de crédito?", EmbedderHash()) == []
    assert await _buscar(session, otro, "tarjetas de crédito", None) == []


async def test_full_text_search_when_there_is_no_embedder(
    session: AsyncSession, negocio: Negocio
) -> None:
    # The Spanish stemmer maps "teñir" and "teñido" to the same lexeme. Any word may match, so
    # "pueden" also hits "Puedes cancelar": full text is noisy, ts_rank puts the best first.
    resultados = await _buscar(session, negocio, "¿me pueden teñir el pelo?", None)

    assert [r.seccion for r in resultados] == ["Teñido", "Cancelaciones"]
    assert {r.metodo for r in resultados} == {"texto"}


async def test_full_text_search_with_only_stopwords_finds_nothing(
    session: AsyncSession, negocio: Negocio
) -> None:
    assert await _buscar(session, negocio, "¿y el de la?", None) == []


async def test_falls_back_to_full_text_if_no_chunk_has_vectors_from_this_model(
    session: AsyncSession,
) -> None:
    negocio = await _negocio(session, "sin-vectores")
    await ingerir_documento(
        session, negocio_id=negocio.id, fuente="politicas.md", markdown=POLITICAS, embedder=None
    )

    resultados = await _buscar(session, negocio, "cancelar mi hora", EmbedderHash())

    assert [(r.seccion, r.metodo) for r in resultados] == [("Cancelaciones", "texto")]


async def test_reingesting_a_file_replaces_its_previous_version(
    session: AsyncSession, negocio: Negocio
) -> None:
    await ingerir_documento(
        session,
        negocio_id=negocio.id,
        fuente="politicas.md",
        markdown="## Formas de pago\nSolo efectivo.",
        embedder=EmbedderHash(),
    )

    documentos = await session.scalar(
        select(func.count()).select_from(Documento).where(Documento.negocio_id == negocio.id)
    )
    resultados = await _buscar(session, negocio, "formas de pago", EmbedderHash())
    assert documentos == 1
    assert [r.contenido for r in resultados] == ["Formas de pago\nSolo efectivo."]


def test_embedder_factory_follows_settings() -> None:
    assert crear_embedder(Settings(embeddings_provider="none")) is None
    assert isinstance(crear_embedder(Settings(embeddings_provider="hash")), EmbedderHash)
    local = crear_embedder(Settings(embeddings_provider="local"))
    assert local is not None
    assert "multilingual" in local.modelo  # created lazily: no model is loaded here
