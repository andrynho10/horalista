"""The agent loop, driven by a scripted FakeProvider: deterministic and free."""

import asyncio
import json
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.agente.loop import RESPUESTAS_DE_RESPALDO, ConfigAgente, Evento, ejecutar_turno
from horalista.agente.proveedores.fake import FakeProvider, Paso, herramienta, texto
from horalista.agente.tipos import (
    DefinicionHerramienta,
    ErrorProveedor,
    Mensaje,
    RespuestaModelo,
)
from horalista.conocimiento.embeddings import EmbedderHash
from horalista.conocimiento.ingesta import ingerir_documento
from horalista.models import (
    Conversacion,
    EstadoConversacion,
    Origen,
    Reserva,
    ResultadoHerramienta,
    ResultadoTurno,
    ToolCall,
    TurnoAgente,
)
from horalista.models import Mensaje as MensajeDB
from tests.dominio.factories import AHORA, MARTES, TELEFONO, Agenda, crear_agenda, en


async def _conversacion(session: AsyncSession, agenda: Agenda) -> UUID:
    conversacion = Conversacion(negocio_id=agenda.negocio.id)
    session.add(conversacion)
    await session.flush()
    return conversacion.id


async def _turno(
    session: AsyncSession,
    proveedor: FakeProvider,
    conversacion_id: UUID,
    mensaje: str,
    config: ConfigAgente | None = None,
) -> list[Evento]:
    return [
        e
        async for e in ejecutar_turno(
            session,
            proveedor,
            conversacion_id=conversacion_id,
            texto=mensaje,
            ahora=AHORA,
            config=config,
        )
    ]


def _tipos(eventos: list[Evento]) -> list[str]:
    return [e.tipo for e in eventos]


def _texto(eventos: list[Evento]) -> str:
    return next(e.datos["texto"] for e in eventos if e.tipo == "mensaje")


async def _ultimo_turno(session: AsyncSession, conversacion_id: UUID) -> TurnoAgente:
    turno = await session.scalar(
        select(TurnoAgente)
        .where(TurnoAgente.conversacion_id == conversacion_id)
        .order_by(TurnoAgente.numero.desc())
    )
    assert turno is not None
    return turno


def _ultimo_resultado(mensajes: list[Mensaje]) -> dict[str, object]:
    """The JSON result of the most recent tool call the model can see."""
    ultimo = next(m for m in reversed(mensajes) if m.rol == "herramienta")
    resultado: dict[str, object] = json.loads(ultimo.texto)
    return resultado


# --- basic shapes -------------------------------------------------------------------------


async def test_text_only_reply(session: AsyncSession) -> None:
    conversacion_id = await _conversacion(session, await crear_agenda(session))
    proveedor = FakeProvider([texto("¡Hola! ¿En qué te ayudo?")])

    eventos = await _turno(session, proveedor, conversacion_id, "hola")

    assert _tipos(eventos) == ["turno_inicio", "pensando", "mensaje", "fin"]
    assert _texto(eventos) == "¡Hola! ¿En qué te ayudo?"
    turno = await _ultimo_turno(session, conversacion_id)
    assert (turno.numero, turno.pasos, turno.resultado) == (1, 1, ResultadoTurno.COMPLETADO)
    assert turno.costo_usd == Decimal(0)
    mensajes = await session.scalar(
        select(func.count())
        .select_from(MensajeDB)
        .where(MensajeDB.conversacion_id == conversacion_id)
    )
    assert mensajes == 2  # customer + assistant


async def test_tool_call_is_executed_traced_and_fed_back(session: AsyncSession) -> None:
    conversacion_id = await _conversacion(session, await crear_agenda(session))
    proveedor = FakeProvider([herramienta("buscar_servicios", {}), texto("Tenemos Color y Corte.")])

    eventos = await _turno(session, proveedor, conversacion_id, "¿qué servicios tienen?")

    assert _tipos(eventos) == [
        "turno_inicio",
        "pensando",
        "herramienta_inicio",
        "herramienta_fin",
        "pensando",
        "mensaje",
        "fin",
    ]
    fin = next(e for e in eventos if e.tipo == "herramienta_fin")
    assert fin.datos["resultado"] == "ok"
    traza = (await session.scalars(select(ToolCall))).all()
    assert [(t.nombre, t.paso, t.resultado) for t in traza] == [
        ("buscar_servicios", 1, ResultadoHerramienta.OK)
    ]
    # The second model call saw the tool result.
    assert "Corte" in str(_ultimo_resultado(proveedor.llamadas_recibidas[1]))


async def test_invalid_arguments_go_back_to_the_model_as_an_error(session: AsyncSession) -> None:
    conversacion_id = await _conversacion(session, await crear_agenda(session))
    proveedor = FakeProvider(
        [herramienta("consultar_disponibilidad", {"servicio": "corte"}), texto("Perdón.")]
    )

    await _turno(session, proveedor, conversacion_id, "hora para corte")

    resultado = next(m for m in proveedor.llamadas_recibidas[1] if m.rol == "herramienta")
    assert resultado.es_error
    assert "servicio_id" in resultado.texto


# --- a full booking across two turns ------------------------------------------------------


def _reservar_primer_bloque(confirmado: bool) -> Paso:
    """Script step that books the first free slot returned by consultar_disponibilidad.
    A function, not a fixed response: ids are only known at run time."""

    def paso(mensajes: list[Mensaje]) -> RespuestaModelo:
        llamada = next(
            ll
            for m in reversed(mensajes)
            for ll in m.llamadas
            if ll.nombre == "consultar_disponibilidad"
        )
        resultado = next(json.loads(m.texto) for m in mensajes if m.llamada_id == llamada.id)
        bloque = resultado["bloques"][0]
        return herramienta(
            "crear_reserva",
            {
                "servicio_id": llamada.argumentos["servicio_id"],
                "profesional_id": bloque["profesional_id"],
                "inicio": bloque["inicio"],
                "cliente_nombre": "Juan Pérez",
                "cliente_telefono": TELEFONO,
                "confirmado": confirmado,
            },
        )

    return paso


async def test_booking_needs_the_customer_reply_between_summary_and_execution(
    session: AsyncSession,
) -> None:
    agenda = await crear_agenda(session)
    conversacion_id = await _conversacion(session, agenda)
    proveedor = FakeProvider(
        [
            herramienta(
                "consultar_disponibilidad",
                {
                    "servicio_id": agenda.corte.id,
                    "fecha_desde": MARTES.isoformat(),
                    "fecha_hasta": MARTES.isoformat(),
                },
            ),
            _reservar_primer_bloque(confirmado=False),
            texto("Te reservo Corte con Ana el martes a las 10:00 por $10.000. ¿Confirmas?"),
        ]
    )

    await _turno(session, proveedor, conversacion_id, "Corte el martes, soy Juan +56900000010")
    assert await session.scalar(select(func.count()).select_from(Reserva)) == 0

    proveedor.agregar(_reservar_primer_bloque(confirmado=True), texto("¡Listo, quedó reservado!"))
    eventos = await _turno(session, proveedor, conversacion_id, "sí, confirmo")

    reserva = await session.scalar(select(Reserva).where(Reserva.negocio_id == agenda.negocio.id))
    assert reserva is not None
    assert reserva.inicio == en(MARTES, "10:00")
    assert reserva.origen == Origen.AGENTE
    assert _texto(eventos) == "¡Listo, quedó reservado!"


async def test_history_of_previous_turns_is_sent_to_the_model(session: AsyncSession) -> None:
    conversacion_id = await _conversacion(session, await crear_agenda(session))
    proveedor = FakeProvider(
        [herramienta("buscar_servicios", {}), texto("Corte y Color."), texto("De nada.")]
    )

    await _turno(session, proveedor, conversacion_id, "servicios?")
    await _turno(session, proveedor, conversacion_id, "gracias")

    vistos = proveedor.llamadas_recibidas[-1]
    assert [m.rol for m in vistos] == [
        "usuario",
        "asistente",
        "herramienta",
        "asistente",
        "usuario",
    ]
    assert (await _ultimo_turno(session, conversacion_id)).numero == 2


# --- limits and failures ------------------------------------------------------------------


async def test_step_limit_stops_the_loop_and_escalates(session: AsyncSession) -> None:
    conversacion_id = await _conversacion(session, await crear_agenda(session))
    proveedor = FakeProvider([herramienta("buscar_servicios", {}) for _ in range(10)])

    eventos = await _turno(session, proveedor, conversacion_id, "x", ConfigAgente(max_pasos=3))

    turno = await _ultimo_turno(session, conversacion_id)
    assert turno.resultado == ResultadoTurno.LIMITE_PASOS
    assert turno.pasos == 3
    assert proveedor.pasos_restantes == 7  # it really stopped calling the model
    assert _texto(eventos) == RESPUESTAS_DE_RESPALDO[ResultadoTurno.LIMITE_PASOS]
    conversacion = await session.get_one(Conversacion, conversacion_id)
    assert conversacion.estado == EstadoConversacion.ESCALADA
    assert turno.transcript[-1]["rol"] == "asistente"  # history stays well-formed


async def test_provider_error_gives_a_friendly_message(session: AsyncSession) -> None:
    conversacion_id = await _conversacion(session, await crear_agenda(session))

    def caido(_: list[Mensaje]) -> RespuestaModelo:
        raise ErrorProveedor("503")

    eventos = await _turno(session, FakeProvider([caido]), conversacion_id, "hola")

    turno = await _ultimo_turno(session, conversacion_id)
    assert turno.resultado == ResultadoTurno.ERROR_PROVEEDOR
    assert _texto(eventos) == RESPUESTAS_DE_RESPALDO[ResultadoTurno.ERROR_PROVEEDOR]
    assert [m["rol"] for m in turno.transcript] == ["usuario", "asistente"]


class _ProveedorLento(FakeProvider):
    async def generar(
        self,
        *,
        sistema: str,
        contexto: str,
        mensajes: list[Mensaje],
        herramientas: list[DefinicionHerramienta],
    ) -> RespuestaModelo:
        await asyncio.sleep(5)
        return texto("tarde")


async def test_slow_model_hits_the_turn_timeout(session: AsyncSession) -> None:
    conversacion_id = await _conversacion(session, await crear_agenda(session))

    eventos = await _turno(
        session, _ProveedorLento(), conversacion_id, "hola", ConfigAgente(timeout_s=0.05)
    )

    assert (await _ultimo_turno(session, conversacion_id)).resultado == ResultadoTurno.TIMEOUT
    assert _texto(eventos) == RESPUESTAS_DE_RESPALDO[ResultadoTurno.TIMEOUT]


async def test_model_refusal_is_recorded(session: AsyncSession) -> None:
    conversacion_id = await _conversacion(session, await crear_agenda(session))
    rechazo = texto("").model_copy(update={"motivo_fin": "rechazo"})

    await _turno(session, FakeProvider([rechazo]), conversacion_id, "algo indebido")

    turno = await _ultimo_turno(session, conversacion_id)
    assert turno.resultado == ResultadoTurno.RECHAZO_MODELO


async def test_escalated_conversation_does_not_call_the_model(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    conversacion = Conversacion(negocio_id=agenda.negocio.id, estado=EstadoConversacion.ESCALADA)
    session.add(conversacion)
    await session.flush()
    proveedor = FakeProvider([])  # any model call would raise GuionAgotado

    eventos = await _turno(session, proveedor, conversacion.id, "¿hola?")

    assert proveedor.llamadas_recibidas == []
    assert _texto(eventos) == RESPUESTAS_DE_RESPALDO[ResultadoTurno.ESCALADA]


async def test_unknown_conversation_raises(session: AsyncSession) -> None:
    with pytest.raises(LookupError):
        await _turno(session, FakeProvider([]), UUID(int=0), "hola")


# --- FAQ ----------------------------------------------------------------------------------


async def test_agent_config_embedder_reaches_the_faq_tool(session: AsyncSession) -> None:
    agenda = await crear_agenda(session)
    await ingerir_documento(
        session,
        negocio_id=agenda.negocio.id,
        fuente="faq.md",
        markdown="## ¿Tienen estacionamiento?\nNo, pero hay estacionamientos pagados cerca.",
        embedder=EmbedderHash(),
    )
    conversacion_id = await _conversacion(session, agenda)
    proveedor = FakeProvider(
        [
            herramienta("responder_faq", {"pregunta": "¿Tienen estacionamiento?"}),
            texto("No tenemos (Fuente: faq.md > ¿Tienen estacionamiento?)."),
        ]
    )

    config = ConfigAgente(embedder=EmbedderHash())
    await _turno(session, proveedor, conversacion_id, "hay estacionamiento?", config)

    resultado = _ultimo_resultado(proveedor.llamadas_recibidas[-1])
    assert resultado["fragmentos"] == [
        {
            "fuente": "faq.md > ¿Tienen estacionamiento?",
            "texto": "¿Tienen estacionamiento?\nNo, pero hay estacionamientos pagados cerca.",
        }
    ]
