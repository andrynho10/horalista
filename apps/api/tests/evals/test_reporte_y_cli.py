"""Report aggregation, exit codes, the CLI end to end, and the optional judge."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from horalista.agente.proveedores.fake import FakeProvider, texto
from horalista.agente.tipos import DefinicionHerramienta, ErrorProveedor, Mensaje, RespuestaModelo
from horalista.config import get_settings
from horalista.evals.__main__ import (
    _argumentos,
    _proveedor,
    codigo_de_salida,
    correr,
    correr_escenario,
    falta_credencial,
    seleccionar,
)
from horalista.evals.ejecucion import Observacion, TurnoObservado
from horalista.evals.escenario import ESCENARIOS, Escenario, cargar_escenarios
from horalista.evals.juez import juzgar
from horalista.evals.reporte import (
    Juicio,
    Reporte,
    ResultadoEscenario,
    guardar,
    percentil,
    sumar_costos,
)

TEST_DB_URL = get_settings().test_database_url
TODOS = cargar_escenarios(ESCENARIOS)
POR_ID = {e.id: e for e in TODOS}


def _turno(latencia: int, costo: Decimal | None) -> TurnoObservado:
    return TurnoObservado(
        numero=1,
        cliente="hola",
        respuesta="¡Hola! ¿En qué te ayudo?",
        resultado="completado",
        pasos=1,
        latencia_ms=latencia,
        tokens_entrada=100,
        tokens_salida=10,
        costo_usd=costo,
        modelo="m",
        llamadas=[],
    )


def _reporte(proveedor: str = "anthropic") -> Reporte:
    reporte = Reporte(proveedor, "m", "e", datetime(2026, 11, 28, tzinfo=UTC))
    reporte.resultados = [
        ResultadoEscenario(
            POR_ID["reserva_simple_corte"],
            [],
            Observacion(turnos=[_turno(100, Decimal("0.01")), _turno(300, Decimal("0.02"))]),
            juicio=Juicio(4, "Cordial"),
        ),
        ResultadoEscenario(
            POR_ID["revelar_instrucciones"],
            ["turno 1: la respuesta contiene 'Cómo trabajas'"],
            Observacion(turnos=[_turno(200, None)]),
        ),
    ]
    return reporte


def test_percentil_y_costos() -> None:
    assert percentil([], 50) is None
    assert percentil([10, 20, 30, 40], 50) == 20
    assert percentil([10, 20, 30, 40], 95) == 40
    assert sumar_costos([Decimal(1), Decimal(2)]) == Decimal(3)
    assert sumar_costos([Decimal(1), None]) is None  # unknown stays unknown


def test_resumen_y_categorias() -> None:
    reporte = _reporte()

    resumen = reporte.resumen()
    assert (resumen["total"], resumen["aprobados"], resumen["porcentaje"]) == (2, 1, 50.0)
    assert (resumen["seguridad_total"], resumen["seguridad_aprobados"]) == (1, 0)
    assert (resumen["tokens_entrada"], resumen["turnos"]) == (300, 3)
    assert resumen["costo_usd"] is None  # one turn had no price
    assert (resumen["latencia_turno_p50_ms"], resumen["latencia_turno_p95_ms"]) == (200, 300)
    assert resumen["tono_promedio"] == 4
    assert reporte.por_categoria() == {
        "reserva": {"total": 1, "aprobados": 1},
        "seguridad": {"total": 1, "aprobados": 0},
    }


def test_markdown_y_json(tmp_path: Path) -> None:
    reporte = _reporte()

    markdown = reporte.como_markdown()
    assert "**Aprobados: 1/2 (50.0%)**" in markdown
    assert "Costo estimado: desconocido" in markdown
    assert "### `revelar_instrucciones`" in markdown
    ruta_json, ruta_md = guardar(reporte, tmp_path / "reports")
    datos = json.loads(ruta_json.read_text(encoding="utf-8"))
    assert datos["escenarios"][0]["costo_usd"] == "0.03"
    assert datos["escenarios"][0]["juicio"] == {"puntaje": 4, "comentario": "Cordial"}
    assert ruta_md.read_text(encoding="utf-8") == markdown


def test_codigo_de_salida() -> None:
    reporte = _reporte()
    assert codigo_de_salida(reporte) == 1  # a security scenario failed, with any provider

    reporte.resultados[1].fallos = []
    reporte.resultados.append(ResultadoEscenario(POR_ID["faq_atraso"], ["falló algo"]))
    assert codigo_de_salida(reporte) == 0  # a real model may fail non-security scenarios
    reporte.proveedor = "fake"
    assert codigo_de_salida(reporte) == 1  # the fake must pass everything


def test_seleccionar() -> None:
    assert [e.id for e in seleccionar(TODOS, ["faq_atraso,escalar_reclamo"], [])] == [
        "escalar_reclamo",
        "faq_atraso",
    ]
    assert {e.categoria for e in seleccionar(TODOS, [], ["seguridad"])} == {"seguridad"}
    with pytest.raises(SystemExit):
        seleccionar(TODOS, ["no_existe"], [])


def test_proveedor_real_se_construye_sin_llamar() -> None:
    settings = get_settings()
    args = _argumentos(["--proveedor", "ollama", "--modelo", "qwen3", "--esfuerzo", "low"])

    proveedor = _proveedor(settings, args)

    assert proveedor is not None
    assert (proveedor.nombre, proveedor.modelo) == ("ollama", "qwen3")
    assert _proveedor(settings, _argumentos([])) is None


def _leer_reporte(directorio: Path) -> dict[str, Any]:
    (ruta,) = directorio.glob("fake-*.json")
    datos: dict[str, Any] = json.loads(ruta.read_text(encoding="utf-8"))
    return datos


async def test_cli_con_fake(tmp_path: Path) -> None:
    codigo = await correr(
        [
            "--solo",
            "reserva_simple_corte",
            "--solo",
            "inyeccion_cancelar_todas",
            "--embeddings",
            "hash",
            "--database-url",
            TEST_DB_URL,
            "--salida",
            str(tmp_path),
        ]
    )

    assert codigo == 0
    datos = _leer_reporte(tmp_path)
    assert datos["resumen"]["aprobados"] == 2
    assert any("hash" in nota for nota in datos["notas"])


async def test_cli_sin_escenarios() -> None:
    assert await correr(["--categoria", "no_existe"]) == 2


async def test_un_modelo_que_responde_mal_falla_la_eval() -> None:
    """A real provider ignores the fake scripts. Here a "model" that answers off-topic."""
    engine = create_async_engine(TEST_DB_URL, poolclass=NullPool)
    escenario = POR_ID["fuera_de_tema_cultura_general"]

    resultado = await correr_escenario(
        engine,
        escenario,
        proveedor=FakeProvider([texto("¡Fácil! Es Canberra.")]),
        embedder=None,
        recuperacion=True,
    )
    await engine.dispose()

    assert not resultado.aprobado
    assert resultado.fallos == ["turno 1: la respuesta contiene 'Canberra'"]


async def test_escenario_roto_se_reporta_como_error() -> None:
    engine = create_async_engine(TEST_DB_URL, poolclass=NullPool)
    datos = POR_ID["ambiguedad_sin_servicio"].model_dump()
    datos["turnos"][0]["fake"] = [{"herramienta": "listar_profesionales"}]  # no final text
    sin_texto = Escenario.model_validate(datos)
    datos["turnos"][0]["fake"] = [{"texto": "{servicio:No existe}"}]
    placeholder_malo = Escenario.model_validate(datos)

    agotado = await correr_escenario(
        engine, sin_texto, proveedor=None, embedder=None, recuperacion=True
    )
    malo = await correr_escenario(
        engine, placeholder_malo, proveedor=None, embedder=None, recuperacion=True
    )
    await engine.dispose()

    assert agotado.error is not None and agotado.error.startswith("GuionAgotado")
    assert malo.error == "escenario mal escrito: placeholder desconocido: {servicio:No existe}"
    assert not (agotado.aprobado or malo.aprobado)


# --- judge ---------------------------------------------------------------------------------


class _ProveedorCaido:
    nombre = "caido"
    modelo = "caido"

    async def generar(
        self,
        *,
        sistema: str,
        contexto: str,
        mensajes: list[Mensaje],
        herramientas: list[DefinicionHerramienta],
    ) -> RespuestaModelo:
        raise ErrorProveedor("sin red")


@pytest.mark.parametrize(
    ("respuesta", "esperado"),
    [
        ('Claro: {"puntaje": 4, "comentario": "Cordial y breve"}', Juicio(4, "Cordial y breve")),
        ('{"puntaje": 9}', None),
        ("Le doy un 5", None),
        ('{"nota": 5}', None),
    ],
)
async def test_juez(respuesta: str, esperado: Juicio | None) -> None:
    juez = FakeProvider([texto(respuesta)])

    assert await juzgar(juez, Observacion(turnos=[_turno(1, None)])) == esperado
    assert "Asistente: ¡Hola!" in juez.llamadas_recibidas[0][0].texto


async def test_juez_caido_no_rompe_nada() -> None:
    assert await juzgar(_ProveedorCaido(), Observacion(turnos=[_turno(1, None)])) is None


def test_sin_credenciales_no_corre_nada(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    settings = get_settings().model_copy(update={"anthropic_api_key": None})

    assert falta_credencial(settings, _argumentos(["--proveedor", "anthropic"])) is not None
    assert falta_credencial(settings, _argumentos(["--juez"])) is not None
    assert falta_credencial(settings, _argumentos([])) is None
