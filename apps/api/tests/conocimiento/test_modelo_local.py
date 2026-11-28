"""Retrieval quality with the real local model over the demo documents.

Slow the first time (downloads ~220 MB), so it only runs when HORALISTA_TEST_MODELO_LOCAL=1
(CI sets it and caches the model). This is also where EmbedderLocal.umbral was calibrated: the
numbers asserted here are the ones measured, not targets. A question set this small is a smoke
test, not an evaluation; the evals in Phase 5 measure retrieval inside full conversations.
"""

import os

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.conocimiento.busqueda import buscar_fragmentos
from horalista.conocimiento.embeddings import EmbedderLocal
from horalista.conocimiento.ingesta import ingerir_directorio
from horalista.models import Negocio
from horalista.seed.run import CONOCIMIENTO

pytestmark = pytest.mark.skipif(
    os.environ.get("HORALISTA_TEST_MODELO_LOCAL") != "1",
    reason="set HORALISTA_TEST_MODELO_LOCAL=1 to run with the real embedding model",
)

# (question as a customer would write it, section that answers it)
EN_DOMINIO = [
    ("¿puedo pagar con tarjeta?", "Formas de pago"),
    ("si llego tarde me atienden igual?", "Puntualidad y atrasos"),
    ("cómo cancelo mi hora?", "Cancelaciones y cambios de hora"),
    ("dónde queda la barbería?", "¿Dónde están ubicados y cómo llego?"),
    ("hay donde dejar el auto?", "¿Tienen estacionamiento?"),
    ("me pueden teñir el pelo?", "¿Hacen teñido o decoloración?"),
    ("venden cera?", "¿Venden productos para el pelo o la barba?"),
    ("mi hijo de 8 años puede ir solo?", "Menores de edad"),
    ("se puede ir sin reservar?", "¿Atienden sin hora?"),
    ("aceptan redcompra?", "Formas de pago"),  # known miss, see below
]
FUERA_DE_DOMINIO = [
    "¿tienen wifi?",
    "aceptan perros?",
    "¿cuál es la capital de Francia?",
    "¿cuánto cuesta el corte?",  # prices live in buscar_servicios, not in the documents
]


@pytest.fixture(scope="module")
def embedder() -> EmbedderLocal:
    return EmbedderLocal()


async def _negocio(session: AsyncSession, slug: str, embedder: EmbedderLocal) -> Negocio:
    negocio = Negocio(
        slug=f"{slug}-test",
        nombre=slug,
        rubro="test",
        direccion="x",
        comuna="x",
        telefono="+56900000999",
    )
    session.add(negocio)
    await session.flush()
    await ingerir_directorio(
        session, negocio_id=negocio.id, directorio=CONOCIMIENTO / slug, embedder=embedder
    )
    return negocio


async def test_relevant_section_is_in_the_top_3(
    session: AsyncSession, embedder: EmbedderLocal
) -> None:
    negocio = await _negocio(session, "barberia-don-pepe", embedder)
    aciertos = []
    for pregunta, seccion in EN_DOMINIO:
        resultados = await buscar_fragmentos(
            session, negocio_id=negocio.id, pregunta=pregunta, embedder=embedder
        )
        aciertos.append(seccion in [r.seccion for r in resultados])

    # Measured: 8/10. Misses: "aceptan redcompra?" (a card brand the model does not relate to
    # payments) and "dónde queda la barbería?" (the word "barbería" pulls generic sections above
    # the location one). Known limitations, reported in docs/adr/0007-embeddings-locales.md.
    assert sum(aciertos) >= 8, list(zip([p for p, _ in EN_DOMINIO], aciertos, strict=True))


async def test_out_of_domain_questions_return_nothing(
    session: AsyncSession, embedder: EmbedderLocal
) -> None:
    negocio = await _negocio(session, "barberia-don-pepe", embedder)
    for pregunta in FUERA_DE_DOMINIO:
        resultados = await buscar_fragmentos(
            session, negocio_id=negocio.id, pregunta=pregunta, embedder=embedder
        )
        assert resultados == [], (pregunta, [(r.seccion, round(r.puntaje, 2)) for r in resultados])


async def test_each_business_only_sees_its_own_documents(
    session: AsyncSession, embedder: EmbedderLocal
) -> None:
    await _negocio(session, "barberia-don-pepe", embedder)
    kine = await _negocio(session, "kine-andes", embedder)

    resultados = await buscar_fragmentos(
        session, negocio_id=kine.id, pregunta="¿Venden cera para el pelo?", embedder=embedder
    )

    assert all(r.fuente in {"faq.md", "politicas.md"} for r in resultados)
    assert not any("cera" in r.contenido for r in resultados)


async def test_kine_questions(session: AsyncSession, embedder: EmbedderLocal) -> None:
    kine = await _negocio(session, "kine-andes", embedder)
    casos = [
        ("¿necesito orden del médico?", "¿Necesito orden médica para atenderme?"),
        ("me reembolsa la isapre?", "Reembolsos de Isapre y Fonasa"),
        ("pueden venir a mi casa?", "¿Atienden a domicilio?"),
    ]
    for pregunta, seccion in casos:
        resultados = await buscar_fragmentos(
            session, negocio_id=kine.id, pregunta=pregunta, embedder=embedder
        )
        assert seccion in [r.seccion for r in resultados], (pregunta, resultados)

    for pregunta in ["¿tienen wifi?", "¿cuál es la capital de Francia?", "hacen pilates?"]:
        resultados = await buscar_fragmentos(
            session, negocio_id=kine.id, pregunta=pregunta, embedder=embedder
        )
        assert resultados == [], (pregunta, [(r.seccion, round(r.puntaje, 2)) for r in resultados])
