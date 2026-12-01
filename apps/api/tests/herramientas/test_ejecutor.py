"""Guardrails of the tool executor: the only door from the model to the database."""

from datetime import UTC
from typing import Any

import pytest
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.conocimiento.embeddings import EmbedderHash
from horalista.conocimiento.ingesta import ingerir_documento
from horalista.herramientas.base import Contexto, Entrada, Herramienta, Riesgo
from horalista.herramientas.catalogo import HERRAMIENTAS, REGISTRO
from horalista.herramientas.ejecutor import Ejecucion, ejecutar_herramienta
from horalista.models import (
    AccionPropuesta,
    Conversacion,
    EstadoConversacion,
    EstadoReserva,
    Negocio,
    Origen,
    Reserva,
    ResultadoHerramienta,
)
from tests.dominio.factories import (
    AHORA,
    LUNES,
    MARTES,
    OTRO_TELEFONO,
    TELEFONO,
    Agenda,
    crear_agenda,
    en,
    reservar,
)

R = ResultadoHerramienta


async def _contexto(
    session: AsyncSession, agenda: Agenda, *, turno: int = 1, **extra: Any
) -> Contexto:
    conversacion = Conversacion(negocio_id=agenda.negocio.id)
    session.add(conversacion)
    await session.flush()
    return Contexto(
        session=session,
        negocio=agenda.negocio,
        ahora=AHORA,
        origen=Origen.AGENTE,
        conversacion=conversacion,
        turno_numero=turno,
        **extra,
    )


def _argumentos_reserva(agenda: Agenda, **cambios: Any) -> dict[str, Any]:
    return {
        "servicio_id": agenda.corte.id,
        "profesional_id": agenda.ana.id,
        "inicio": en(MARTES, "10:00").isoformat(),
        "cliente_nombre": "Juan Pérez",
        "cliente_telefono": TELEFONO,
        **cambios,
    }


async def _reservas(session: AsyncSession, negocio: Negocio) -> int:
    total = await session.scalar(
        select(func.count()).select_from(Reserva).where(Reserva.negocio_id == negocio.id)
    )
    return total or 0


async def _ejecutar(ctx: Contexto, nombre: str, argumentos: dict[str, Any]) -> Ejecucion:
    return await ejecutar_herramienta(ctx, nombre, argumentos)


# --- schema and validation ----------------------------------------------------------------


def test_tool_names_are_unique_and_schemas_hide_business_and_conversation_ids() -> None:
    assert len(REGISTRO) == len(HERRAMIENTAS)
    for herramienta in HERRAMIENTAS:
        esquema = herramienta.definicion().esquema
        assert esquema["additionalProperties"] is False, herramienta.nombre
        assert "negocio_id" not in esquema["properties"], herramienta.nombre
        assert "conversacion_id" not in esquema["properties"], herramienta.nombre


async def test_unknown_tool_is_a_validation_error(session: AsyncSession) -> None:
    ctx = await _contexto(session, await crear_agenda(session))

    ejecucion = await _ejecutar(ctx, "borrar_todo", {})

    assert ejecucion.resultado == R.ERROR_VALIDACION
    assert "buscar_servicios" in ejecucion.salida["mensaje"]


@pytest.mark.parametrize(
    ("cambios", "campo"),
    [
        ({"negocio_id": 999}, "negocio_id"),  # invented argument
        ({"servicio_id": "corte"}, "servicio_id"),  # wrong type
        ({"inicio": "2030-03-05T10:00:00"}, "inicio"),  # no timezone
    ],
)
async def test_invalid_arguments_are_explained_and_nothing_runs(
    session: AsyncSession, cambios: dict[str, Any], campo: str
) -> None:
    agenda = await crear_agenda(session)
    ctx = await _contexto(session, agenda)

    ejecucion = await _ejecutar(ctx, "crear_reserva", _argumentos_reserva(agenda, **cambios))

    assert ejecucion.resultado == R.ERROR_VALIDACION
    assert ejecucion.es_error
    assert campo in ejecucion.salida["mensaje"]
    assert await _reservas(session, agenda.negocio) == 0


# --- read tools ---------------------------------------------------------------------------


async def test_services_come_with_formatted_price(session: AsyncSession) -> None:
    ctx = await _contexto(session, await crear_agenda(session))

    ejecucion = await _ejecutar(ctx, "buscar_servicios", {"consulta": "corte"})

    assert ejecucion.resultado == R.OK
    assert ejecucion.salida["servicios"][0]["precio"] == "$10.000"


async def test_availability_can_be_filtered_by_time_of_day(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    ctx = await _contexto(session, agenda)

    ejecucion = await _ejecutar(
        ctx,
        "consultar_disponibilidad",
        {
            "servicio_id": agenda.corte.id,
            "fecha_desde": MARTES.isoformat(),
            "fecha_hasta": MARTES.isoformat(),
            "hora_desde": "15:00",
        },
    )

    horas = [b["inicio"][11:16] for b in ejecucion.salida["bloques"]]
    assert horas[0] == "15:00"
    assert all(h >= "15:00" for h in horas)


async def test_the_same_start_and_end_time_asks_for_that_exact_slot(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    ctx = await _contexto(session, agenda)

    ejecucion = await _ejecutar(
        ctx,
        "consultar_disponibilidad",
        {
            "servicio_id": agenda.corte.id,
            "fecha_desde": MARTES.isoformat(),
            "fecha_hasta": MARTES.isoformat(),
            "profesional_id": agenda.ana.id,
            "hora_desde": "15:00",
            "hora_hasta": "15:00",
        },
    )

    assert [b["inicio"][11:16] for b in ejecucion.salida["bloques"]] == ["15:00"]


async def test_availability_is_capped_and_says_so(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    ctx = await _contexto(session, agenda)

    ejecucion = await _ejecutar(
        ctx,
        "consultar_disponibilidad",
        {
            "servicio_id": agenda.corte.id,
            "fecha_desde": MARTES.isoformat(),
            "fecha_hasta": MARTES.isoformat(),
        },
    )

    assert len(ejecucion.salida["bloques"]) == 20
    assert ejecucion.salida["total"] > 20
    assert "Acota" in ejecucion.salida["nota"]


async def test_empty_availability_suggests_alternatives(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    ctx = await _contexto(session, agenda)

    ejecucion = await _ejecutar(
        ctx,
        "consultar_disponibilidad",
        {
            "servicio_id": agenda.corte.id,
            "fecha_desde": MARTES.isoformat(),
            "fecha_hasta": MARTES.isoformat(),
            "hora_desde": "21:00",
        },
    )

    assert ejecucion.salida["bloques"] == []
    assert "otros días" in ejecucion.salida["nota"]


# --- confirmation guard -------------------------------------------------------------------


async def test_first_call_is_a_dry_run_with_a_summary(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    ctx = await _contexto(session, agenda)

    ejecucion = await _ejecutar(ctx, "crear_reserva", _argumentos_reserva(agenda))

    assert ejecucion.resultado == R.REQUIERE_CONFIRMACION
    resumen = ejecucion.salida["resumen"]
    assert "Corte con Ana" in resumen
    assert "martes 5 de marzo a las 10:00" in resumen
    assert "$10.000" in resumen
    assert await _reservas(session, agenda.negocio) == 0  # dry run: nothing saved
    assert ctx.conversacion is not None
    assert ctx.conversacion.confirmacion_pendiente is not None


async def test_dry_run_reports_rule_violations_before_asking_the_customer(
    session: AsyncSession,
) -> None:
    agenda = await crear_agenda(session)
    ctx = await _contexto(session, agenda)

    ejecucion = await _ejecutar(
        ctx, "crear_reserva", _argumentos_reserva(agenda, inicio=en(MARTES, "21:00").isoformat())
    )

    assert ejecucion.resultado == R.BLOQUEADA
    assert ejecucion.salida["error"] == "fuera_de_horario"


async def test_confirming_in_the_same_turn_is_blocked(session: AsyncSession) -> None:
    """The model cannot ask and answer its own question: the customer must reply first."""
    agenda = await crear_agenda(session)
    ctx = await _contexto(session, agenda)
    await _ejecutar(ctx, "crear_reserva", _argumentos_reserva(agenda))

    ejecucion = await _ejecutar(ctx, "crear_reserva", _argumentos_reserva(agenda, confirmado=True))

    assert ejecucion.resultado == R.BLOQUEADA
    assert ejecucion.salida["error"] == "confirmacion_requerida"
    assert await _reservas(session, agenda.negocio) == 0


async def test_confirming_in_the_next_turn_creates_the_booking(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    ctx = await _contexto(session, agenda)
    await _ejecutar(ctx, "crear_reserva", _argumentos_reserva(agenda))
    ctx.turno_numero = 2  # the customer answered "sí"

    ejecucion = await _ejecutar(ctx, "crear_reserva", _argumentos_reserva(agenda, confirmado=True))

    assert ejecucion.resultado == R.OK
    assert ejecucion.salida["estado"] == "confirmada"
    assert await _reservas(session, agenda.negocio) == 1
    assert ctx.conversacion is not None
    assert ctx.conversacion.confirmacion_pendiente is None


async def test_confirming_different_data_than_the_summary_is_blocked(
    session: AsyncSession,
) -> None:
    agenda = await crear_agenda(session)
    ctx = await _contexto(session, agenda)
    await _ejecutar(ctx, "crear_reserva", _argumentos_reserva(agenda))
    ctx.turno_numero = 2

    ejecucion = await _ejecutar(
        ctx,
        "crear_reserva",
        _argumentos_reserva(agenda, inicio=en(MARTES, "11:00").isoformat(), confirmado=True),
    )

    assert ejecucion.salida["error"] == "confirmacion_requerida"


async def test_confirming_without_any_summary_is_blocked(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    ctx = await _contexto(session, agenda, turno=5)

    ejecucion = await _ejecutar(ctx, "crear_reserva", _argumentos_reserva(agenda, confirmado=True))

    assert ejecucion.salida["error"] == "confirmacion_requerida"


async def test_same_moment_in_another_offset_counts_as_the_same_data(
    session: AsyncSession,
) -> None:
    agenda = await crear_agenda(session)
    ctx = await _contexto(session, agenda)
    await _ejecutar(ctx, "crear_reserva", _argumentos_reserva(agenda))
    ctx.turno_numero = 2
    en_utc = en(MARTES, "10:00").astimezone(UTC).isoformat()  # "...T13:00:00+00:00"

    ejecucion = await _ejecutar(
        ctx, "crear_reserva", _argumentos_reserva(agenda, inicio=en_utc, confirmado=True)
    )

    assert ejecucion.resultado == R.OK


# --- phone binding ------------------------------------------------------------------------


async def test_a_second_phone_in_the_same_conversation_is_blocked(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    ctx = await _contexto(session, agenda)
    await _ejecutar(ctx, "buscar_reservas_cliente", {"telefono": "9 0000 0010"})

    ejecucion = await _ejecutar(ctx, "buscar_reservas_cliente", {"telefono": OTRO_TELEFONO})

    assert ejecucion.resultado == R.BLOQUEADA
    assert ejecucion.salida["error"] == "telefono_distinto"
    assert "0010" in ejecucion.salida["mensaje"]
    assert OTRO_TELEFONO not in ejecucion.salida["mensaje"]


async def test_binding_survives_a_failed_tool_call(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    ctx = await _contexto(session, agenda)
    fuera_de_horario = _argumentos_reserva(agenda, inicio=en(MARTES, "21:00").isoformat())

    await _ejecutar(ctx, "crear_reserva", fuera_de_horario)

    assert ctx.conversacion is not None
    assert ctx.conversacion.telefono_cliente == TELEFONO


async def test_customer_only_sees_own_bookings(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    await reservar(session, agenda, en(MARTES, "10:00"))
    await reservar(session, agenda, en(MARTES, "11:00"), telefono=OTRO_TELEFONO)
    ctx = await _contexto(session, agenda)

    ejecucion = await _ejecutar(ctx, "buscar_reservas_cliente", {"telefono": TELEFONO})

    assert len(ejecucion.salida["reservas"]) == 1
    assert "Juan Pérez" in ejecucion.salida["reservas"][0]["resumen"]


# --- human in the loop --------------------------------------------------------------------


async def test_late_cancellation_ends_as_a_proposal_not_a_cancellation(
    session: AsyncSession,
) -> None:
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(LUNES, "15:00"))  # 6 h after AHORA
    ctx = await _contexto(session, agenda)
    argumentos = {"reserva_id": reserva.id, "telefono": TELEFONO}

    resumen = await _ejecutar(ctx, "cancelar_reserva", argumentos)
    ctx.turno_numero = 2
    final = await _ejecutar(ctx, "cancelar_reserva", {**argumentos, "confirmado": True})

    assert "pendiente de aprobación" in resumen.salida["resumen"]
    assert final.resultado == R.PROPUESTA
    assert final.salida["estado"] == "pendiente_aprobacion"
    assert reserva.estado == EstadoReserva.CONFIRMADA
    accion = await session.get(AccionPropuesta, final.salida["accion_id"])
    assert accion is not None
    assert accion.tipo == "cancelar_reserva"
    assert ctx.conversacion is not None
    assert accion.conversacion_id == ctx.conversacion.id


async def test_proposal_only_channel_never_runs_sensitive_tools(session: AsyncSession) -> None:
    """MCP: no chat customer (so no confirmation step) and sensitive tools only propose."""
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))
    ctx = Contexto(
        session=session,
        negocio=agenda.negocio,
        ahora=AHORA,
        origen=Origen.MCP,
        solo_propuestas_sensibles=True,
    )

    cancelacion = await _ejecutar(
        ctx, "cancelar_reserva", {"reserva_id": reserva.id, "telefono": TELEFONO}
    )
    argumentos = _argumentos_reserva(agenda, inicio=en(MARTES, "12:00").isoformat())
    ensayo = await _ejecutar(ctx, "crear_reserva", argumentos)
    reservas_tras_ensayo = await _reservas(session, agenda.negocio)
    nueva = await _ejecutar(ctx, "crear_reserva", {**argumentos, "confirmado": True})
    await session.refresh(reserva)  # the dry run's rolled-back savepoint expired it

    assert cancelacion.resultado == R.PROPUESTA
    assert reserva.estado == EstadoReserva.CONFIRMADA
    # Write (not sensitive): confirmado=false is still a dry run, true runs it at once (no
    # later customer turn exists outside a chat).
    assert ensayo.resultado == R.REQUIERE_CONFIRMACION
    assert "martes 5 de marzo a las 12:00" in ensayo.salida["resumen"]
    assert reservas_tras_ensayo == 1
    assert nueva.resultado == R.OK
    assert await _reservas(session, agenda.negocio) == 2


async def test_proposal_only_channel_refuses_an_invalid_proposal(session: AsyncSession) -> None:
    """The dry run before proposing: a wrong phone is refused, no proposal reaches the inbox."""
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))
    ctx = Contexto(
        session=session,
        negocio=agenda.negocio,
        ahora=AHORA,
        origen=Origen.MCP,
        solo_propuestas_sensibles=True,
    )

    ejecucion = await _ejecutar(
        ctx, "cancelar_reserva", {"reserva_id": reserva.id, "telefono": OTRO_TELEFONO}
    )

    assert ejecucion.resultado == R.BLOQUEADA
    assert await session.scalar(select(func.count()).select_from(AccionPropuesta)) == 0


async def test_escalation_marks_the_conversation(session: AsyncSession) -> None:
    ctx = await _contexto(session, await crear_agenda(session))

    ejecucion = await _ejecutar(ctx, "escalar_a_humano", {"motivo": "Cliente pide hablar con Pepe"})

    assert ejecucion.resultado == R.OK
    assert ctx.conversacion is not None
    assert ctx.conversacion.estado == EstadoConversacion.ESCALADA


# --- unexpected errors --------------------------------------------------------------------


class _VacioIn(Entrada):
    pass


class _VacioOut(BaseModel):
    pass


async def test_a_crashing_tool_is_reported_and_its_changes_rolled_back(
    session: AsyncSession,
) -> None:
    agenda = await crear_agenda(session)
    ctx = await _contexto(session, agenda)

    async def rota(ctx: Contexto, _: _VacioIn) -> _VacioOut:
        await reservar(ctx.session, agenda, en(MARTES, "10:00"))  # a change...
        raise RuntimeError("bug")  # ...then a crash

    herramienta = Herramienta(
        nombre="rota",
        descripcion="x",
        entrada=_VacioIn,
        salida=_VacioOut,
        riesgo=Riesgo.WRITE,
        ejecutar=rota,
    )

    ejecucion = await ejecutar_herramienta(ctx, "rota", {}, registro={"rota": herramienta})

    assert ejecucion.resultado == R.ERROR_INTERNO
    assert "bug" not in ejecucion.salida["mensaje"]  # internals are not shown to the model
    assert await _reservas(session, agenda.negocio) == 0


# --- remaining tools ----------------------------------------------------------------------


async def test_professionals_can_be_listed_by_service(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    ctx = await _contexto(session, agenda)

    ejecucion = await _ejecutar(ctx, "listar_profesionales", {"servicio_id": agenda.color.id})

    assert [p["nombre"] for p in ejecucion.salida["profesionales"]] == ["Ana"]
    assert "Alisado" not in ejecucion.salida["profesionales"][0]["servicios"]  # inactive


async def test_reschedule_goes_through_summary_then_confirmation(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))
    ctx = await _contexto(session, agenda)
    argumentos = {
        "reserva_id": reserva.id,
        "telefono": TELEFONO,
        "nuevo_inicio": en(MARTES, "16:00").isoformat(),
    }

    resumen = await _ejecutar(ctx, "reprogramar_reserva", argumentos)
    ctx.turno_numero = 2
    final = await _ejecutar(ctx, "reprogramar_reserva", {**argumentos, "confirmado": True})

    assert "martes 5 de marzo a las 16:00" in resumen.salida["resumen"]
    assert final.resultado == R.OK
    assert final.salida["inicio"].startswith("2030-03-05T16:00")


async def test_proposal_only_channel_turns_reschedule_into_a_proposal(
    session: AsyncSession,
) -> None:
    agenda = await crear_agenda(session)
    reserva = await reservar(session, agenda, en(MARTES, "10:00"))
    ctx = Contexto(
        session=session,
        negocio=agenda.negocio,
        ahora=AHORA,
        origen=Origen.MCP,
        solo_propuestas_sensibles=True,
    )

    ejecucion = await _ejecutar(
        ctx,
        "reprogramar_reserva",
        {
            "reserva_id": reserva.id,
            "telefono": TELEFONO,
            "nuevo_inicio": en(MARTES, "16:00").isoformat(),
        },
    )

    assert ejecucion.resultado == R.PROPUESTA
    accion = await session.get_one(AccionPropuesta, ejecucion.salida["accion_id"])
    assert accion.parametros["nuevo_inicio"] == "2030-03-05T19:00:00+00:00"


# --- responder_faq ------------------------------------------------------------------------


async def _con_faq(session: AsyncSession, agenda: Agenda) -> None:
    await ingerir_documento(
        session,
        negocio_id=agenda.negocio.id,
        fuente="politicas.md",
        markdown="## Formas de pago\nAceptamos efectivo y tarjetas de débito y crédito.",
        embedder=EmbedderHash(),
    )


async def test_faq_returns_chunks_with_their_source(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    await _con_faq(session, agenda)
    ctx = await _contexto(session, agenda, embedder=EmbedderHash())

    ejecucion = await _ejecutar(ctx, "responder_faq", {"pregunta": "¿Aceptan tarjeta de crédito?"})

    assert ejecucion.resultado == R.OK
    [fragmento] = ejecucion.salida["fragmentos"]
    assert fragmento["fuente"] == "politicas.md > Formas de pago"
    assert "débito" in fragmento["texto"]
    assert "No menciones nombres de archivos" in ejecucion.salida["instruccion"]


async def test_faq_without_results_tells_the_model_not_to_invent(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    await _con_faq(session, agenda)
    ctx = await _contexto(session, agenda, embedder=EmbedderHash())

    ejecucion = await _ejecutar(ctx, "responder_faq", {"pregunta": "¿Tienen wifi gratis?"})

    assert ejecucion.resultado == R.OK
    assert ejecucion.salida["fragmentos"] == []
    assert "no lo sabes" in ejecucion.salida["instruccion"]


async def test_faq_uses_full_text_search_without_embedder(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    await _con_faq(session, agenda)
    ctx = await _contexto(session, agenda)  # embedder=None

    ejecucion = await _ejecutar(ctx, "responder_faq", {"pregunta": "pago con tarjetas"})

    assert [f["fuente"] for f in ejecucion.salida["fragmentos"]] == [
        "politicas.md > Formas de pago"
    ]


async def test_faq_question_is_validated(session: AsyncSession) -> None:
    ctx = await _contexto(session, await crear_agenda(session))

    ejecucion = await _ejecutar(ctx, "responder_faq", {"pregunta": "?"})

    assert ejecucion.resultado == R.ERROR_VALIDACION
