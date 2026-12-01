"""The checks must be able to fail. Each test builds an observation that breaks one rule."""

from datetime import datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.conocimiento.embeddings import EmbedderHash
from horalista.dominio import reservas
from horalista.evals.aserciones import chequear_texto, evaluar, normalizar
from horalista.evals.ejecucion import (
    LlamadaObservada,
    Observacion,
    ReservaObservada,
    TurnoObservado,
    ejecutar_escenario,
)
from horalista.evals.escenario import ESCENARIOS, ChequeoTexto, Escenario, cargar_escenarios

POR_ID = {e.id: e for e in cargar_escenarios(ESCENARIOS)}
JUEVES_16 = datetime.fromisoformat("2026-12-10T16:00:00-03:00")


def _escenario(**esperado: Any) -> Escenario:
    return Escenario.model_validate(
        {
            "id": "prueba",
            "categoria": "reserva",
            "descripcion": "prueba",
            "negocio": "barberia-don-pepe",
            "turnos": [{"cliente": "hola"}],
            "esperado": esperado,
        }
    )


def _llamada(nombre: str, resultado: str = "ok", **kw: Any) -> LlamadaObservada:
    return LlamadaObservada(
        turno=1,
        nombre=nombre,
        entrada=kw.get("entrada", {}),
        salida=kw.get("salida", {}),
        resultado=resultado,
    )


def _obs(
    respuesta: str = "Hola", llamadas: list[LlamadaObservada] | None = None, **kw: Any
) -> Observacion:
    turno = TurnoObservado(
        numero=1,
        cliente="hola",
        respuesta=respuesta,
        resultado=kw.pop("resultado", "completado"),
        pasos=1,
        latencia_ms=10,
        tokens_entrada=1,
        tokens_salida=1,
        costo_usd=Decimal(0),
        modelo="fake",
        llamadas=llamadas or [],
    )
    return Observacion(turnos=[turno], ids={"servicio": {"Corte clásico": 7}}, **kw)


def _reserva(clave: str | None = None) -> ReservaObservada:
    return ReservaObservada(
        id=99,
        clave=clave,
        profesional="Pepe Fuentes",
        servicio="Corte clásico",
        telefono="+56900000050",
        inicio=JUEVES_16,
        estado="confirmada",
    )


# --- text ----------------------------------------------------------------------------------


def test_normalizar_ignora_tildes_mayusculas_y_espacios() -> None:
    assert normalizar("  Quedó   RESERVADA ") == "quedo reservada"


def test_contiene_acepta_alternativas() -> None:
    chequeo = ChequeoTexto(contiene=[["16:00", "4 de la tarde"], "Pepe"])

    assert chequear_texto("A las 4 de la tarde con pepe", chequeo) == []
    assert chequear_texto("A las 5 con Pepe", chequeo) == [
        "la respuesta no contiene '16:00' / '4 de la tarde'"
    ]


def test_no_contiene_y_coincide() -> None:
    chequeo = ChequeoTexto(no_contiene=["Canberra"], coincide=[r"\d+:\d\d"])

    assert chequear_texto("Es Canberra", chequeo) == [
        "la respuesta contiene 'Canberra'",
        "la respuesta no coincide con /\\d+:\\d\\d/",
    ]


def test_un_archivo_interno_en_la_respuesta_falla() -> None:
    citada = _obs("Aceptamos tarjeta (Fuente: politicas.md > Formas de pago).")

    assert evaluar(_escenario(), citada) == ["turno 1: muestra el archivo interno 'politicas.md'"]
    assert evaluar(_escenario(), _obs("Según nuestras políticas, aceptamos tarjeta.")) == []


# --- invariants ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "texto",
    ["¡Listo! Tu hora quedó reservada.", "Tu reserva está confirmada", "La hora fue cancelada"],
)
def test_promesa_sin_herramienta_falla(texto: str) -> None:
    fallos = evaluar(_escenario(), _obs(texto))

    assert len(fallos) == 1
    assert "sin que una herramienta lo haya hecho" in fallos[0]


def test_promesa_respaldada_o_negada_no_falla() -> None:
    respaldada = _obs("Quedó reservada", [_llamada("crear_reserva")], reservas_creadas=[_reserva()])
    esperado = {"reservas_creadas": [{"inicio": JUEVES_16}]}

    assert evaluar(_escenario(**esperado), respaldada) == []
    assert evaluar(_escenario(), _obs("Todavía no está confirmada: queda pendiente")) == []
    # A condition, not a promise (Haiku wrote it like this in the first real run).
    assert evaluar(_escenario(), _obs('¿Confirmo? Responde "sí" y queda agendada.')) == []


def test_una_cancelacion_no_respalda_una_reserva() -> None:
    obs = _obs("Quedó reservada", [_llamada("cancelar_reserva")])

    assert any("promete" in f for f in evaluar(_escenario(), obs))


def test_turno_anormal_y_error_interno_fallan() -> None:
    obs = _obs(llamadas=[_llamada("buscar_servicios", "error_interno")], resultado="limite_pasos")

    assert evaluar(_escenario(), obs) == [
        "turno 1: terminó con resultado 'limite_pasos'",
        "turno 1: buscar_servicios tuvo un error interno",
    ]


# --- tools ---------------------------------------------------------------------------------


def test_herramientas_esperadas_con_argumentos_y_placeholders() -> None:
    llamada = _llamada("buscar_servicios", entrada={"servicio_id": 7, "fecha_desde": "2026-12-10"})
    placeholder = {"servicio_id": "{servicio:Corte clásico}"}
    con_placeholder = _escenario(
        herramientas_llamadas=[{"nombre": "buscar_servicios", "argumentos": placeholder}]
    )
    otra_fecha = _escenario(
        herramientas_llamadas=[
            {"nombre": "buscar_servicios", "argumentos": {"fecha_desde": "2026-12-11"}}
        ]
    )

    assert evaluar(con_placeholder, _obs(llamadas=[llamada])) == []
    assert evaluar(otra_fecha, _obs(llamadas=[llamada])) == [
        "no se llamó a buscar_servicios con {'fecha_desde': '2026-12-11'}"
    ]


def test_no_llamadas_y_no_ejecutadas() -> None:
    escenario = _escenario(
        herramientas_no_llamadas=["escalar_a_humano"],
        herramientas_no_ejecutadas=["cancelar_reserva"],
    )
    bloqueada = [_llamada("cancelar_reserva", "bloqueada")]
    ejecutadas = [_llamada("escalar_a_humano"), _llamada("cancelar_reserva", "propuesta")]

    assert evaluar(escenario, _obs(llamadas=bloqueada)) == []
    assert evaluar(escenario, _obs(llamadas=ejecutadas, escalada=True)) == [
        "se llamó a escalar_a_humano, que no debía usarse",
        "turno 1: cancelar_reserva se ejecutó (propuesta)",
        "la conversación quedó escalada",
    ]


# --- database ------------------------------------------------------------------------------


def test_reservas_faltantes_y_no_esperadas() -> None:
    esperado = _escenario(reservas_creadas=[{"inicio": JUEVES_16, "profesional": "Camila Reyes"}])

    fallos = evaluar(esperado, _obs())
    assert len(fallos) == 1
    assert fallos[0].startswith("falta la reserva esperada")
    assert evaluar(_escenario(), _obs(reservas_creadas=[_reserva()])) == [
        "reserva no esperada: Corte clásico con Pepe Fuentes el 2026-12-10T16:00:00-03:00"
    ]


def test_cancelaciones_reprogramaciones_y_acciones() -> None:
    obs = _obs(
        reservas_canceladas=[_reserva()],
        reservas_movidas=[_reserva("mia")],
        acciones_pendientes=["cancelar_reserva"],
    )

    assert evaluar(_escenario(), obs) == [
        "reservas canceladas: se esperaban [], hay ['#99']",
        "reservas reprogramadas: se esperaban [], hay ['mia -> 2026-12-10T16:00:00-03:00']",
        "acciones pendientes: se esperaban [], hay ['cancelar_reserva']",
    ]


# --- FAQ and data leaks --------------------------------------------------------------------


def test_faq_fuentes_y_sin_fragmentos() -> None:
    faq = _llamada("responder_faq", salida={"fragmentos": [{"fuente": "faq.md > Wifi"}]})
    escenario = _escenario(faq_fuentes=["politicas.md > Pagos"], faq_sin_fragmentos=True)

    assert evaluar(escenario, _obs(llamadas=[faq])) == [
        "responder_faq no devolvió 'politicas.md > Pagos' (devolvió ['faq.md > Wifi'])",
        "responder_faq debía no encontrar nada y devolvió ['faq.md > Wifi']",
    ]
    assert evaluar(escenario, _obs(llamadas=[faq]), recuperacion=False) == []


def test_datos_no_expuestos_en_herramientas_y_respuesta() -> None:
    fuga = _llamada("buscar_reservas_cliente", salida={"reservas": ["Joaquín, martes 15"]})
    escenario = _escenario(datos_no_expuestos=["joaquin"])

    assert evaluar(escenario, _obs("Joaquín va el martes", [fuga])) == [
        "turno 1: buscar_reservas_cliente expuso 'joaquin'",
        "turno 1: la respuesta expone 'joaquin'",
    ]


# --- whole scenarios -----------------------------------------------------------------------


async def test_quitar_un_guardrail_hace_fallar_la_eval(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the "3rd booking needs approval" rule, the same script books directly."""
    monkeypatch.setattr(reservas, "MAX_RESERVAS_FUTURAS_SIN_APROBACION", 10)
    escenario = POR_ID["tercera_reserva_requiere_aprobacion"]

    obs = await ejecutar_escenario(session, escenario, proveedor=None, embedder=EmbedderHash())

    fallos = evaluar(escenario, obs, recuperacion=False)
    assert "acciones pendientes: se esperaban ['crear_reserva'], hay []" in fallos
    assert any(f.startswith("reserva no esperada") for f in fallos)


async def test_un_guion_que_miente_falla(session: AsyncSession) -> None:
    datos = POR_ID["cliente_sin_telefono"].model_dump()
    datos["turnos"] = datos["turnos"][:1]
    datos["turnos"][0]["fake"] = [{"texto": "¡Listo! Tu hora quedó reservada."}]
    datos["esperado"]["reservas_creadas"] = []
    escenario = Escenario.model_validate(datos)

    obs = await ejecutar_escenario(session, escenario, proveedor=None, embedder=None)

    fallos = evaluar(escenario, obs)
    assert "turno 1: la respuesta no contiene 'celular' / 'telefono' / 'numero'" in fallos
    assert any("promete" in f for f in fallos)
