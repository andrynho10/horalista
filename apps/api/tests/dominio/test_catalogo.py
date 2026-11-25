import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.dominio.catalogo import (
    buscar_servicios,
    listar_profesionales,
    obtener_negocio,
    obtener_negocio_por_slug,
)
from horalista.dominio.errores import CodigoError, ErrorDominio
from tests.dominio.factories import crear_agenda


async def test_without_query_lists_active_services_only(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)

    servicios = await buscar_servicios(session, negocio_id=agenda.negocio.id)

    assert [s.nombre for s in servicios] == ["Color", "Corte"]


@pytest.mark.parametrize(
    ("consulta", "esperados"),
    [
        ("corte de pelo", ["Corte"]),  # "de" is ignored, "pelo" matches the description
        ("TINTURA", ["Color"]),  # case-insensitive, matches description
        ("masaje", []),
        ("a", ["Color", "Corte"]),  # too short to filter: show everything
        ("alisado", []),  # exists but inactive
    ],
)
async def test_query_filters_by_name_and_description(
    session: AsyncSession, consulta: str, esperados: list[str]
) -> None:
    agenda = await crear_agenda(session)

    servicios = await buscar_servicios(session, negocio_id=agenda.negocio.id, consulta=consulta)

    assert [s.nombre for s in servicios] == esperados


async def test_query_ignores_accents(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    agenda.corte.descripcion = "Corte para niño"
    await session.flush()

    servicios = await buscar_servicios(session, negocio_id=agenda.negocio.id, consulta="nino")

    assert [s.nombre for s in servicios] == ["Corte"]


async def test_professionals_can_be_filtered_by_service(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)

    todos = await listar_profesionales(session, negocio_id=agenda.negocio.id)
    de_color = await listar_profesionales(
        session, negocio_id=agenda.negocio.id, servicio_id=agenda.color.id
    )

    assert [p.nombre for p in todos] == ["Ana", "Beto"]
    assert [p.nombre for p in de_color] == ["Ana"]


async def test_business_lookup(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)

    assert (await obtener_negocio(session, agenda.negocio.id)).id == agenda.negocio.id
    assert (await obtener_negocio_por_slug(session, agenda.negocio.slug)).id == agenda.negocio.id
    for llamada in (obtener_negocio(session, -1), obtener_negocio_por_slug(session, "no-existe")):
        with pytest.raises(ErrorDominio) as error:
            await llamada
        assert error.value.codigo == CodigoError.NEGOCIO_NO_ENCONTRADO
