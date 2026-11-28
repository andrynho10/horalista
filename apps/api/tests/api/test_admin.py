"""Admin API end to end: login, business isolation, agenda, traces, approvals and metrics.

The data comes from playing eval scenarios with the FakeProvider: real conversations, real tool
calls and real pending actions, without writing fixtures by hand.
"""

from collections.abc import AsyncIterator
from datetime import datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.api.auth import COOKIE, hashear, verificar
from horalista.api.deps import get_reloj
from horalista.config import Settings, validar_produccion
from horalista.db import get_session
from horalista.evals.ejecucion import AHORA, ejecutar_escenario
from horalista.evals.escenario import ESCENARIOS, cargar_escenarios
from horalista.main import app
from horalista.models import (
    AccionPropuesta,
    Cliente,
    Conversacion,
    EstadoAccion,
    EstadoReserva,
    Origen,
    Profesional,
    Reserva,
    Servicio,
)
from horalista.seed.run import sembrar

ESCENARIOS_POR_ID = {e.id: e for e in cargar_escenarios(ESCENARIOS)}
PASSWORD = "demo1234"


@pytest.fixture
async def api(session: AsyncSession) -> AsyncIterator[AsyncClient]:
    async def misma_sesion() -> AsyncIterator[AsyncSession]:
        yield session  # every request shares the test transaction (rolled back at the end)

    app.dependency_overrides[get_session] = misma_sesion
    app.dependency_overrides[get_reloj] = lambda: lambda: AHORA
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as cliente:
        yield cliente
    app.dependency_overrides.clear()


async def _escenario(session: AsyncSession, id_: str) -> None:
    """Seed the demo businesses and play one eval scenario."""
    await ejecutar_escenario(session, ESCENARIOS_POR_ID[id_], proveedor=None, embedder=None)


async def _login(api: AsyncClient, usuario: str = "donpepe") -> None:
    respuesta = await api.post("/admin/login", json={"usuario": usuario, "password": PASSWORD})
    assert respuesta.status_code == 200, respuesta.text


# --- auth -----------------------------------------------------------------------------------


def test_hash_argon2() -> None:
    h = hashear("secreta")
    assert h.startswith("$argon2id$")
    assert "secreta" not in h
    assert verificar(h, "secreta")
    assert not verificar(h, "otra")
    assert not verificar("no-es-un-hash", "secreta")


async def test_login_pone_cookie_httponly(api: AsyncClient, session: AsyncSession) -> None:
    await sembrar(session, AHORA.date())

    respuesta = await api.post("/admin/login", json={"usuario": "donpepe", "password": PASSWORD})

    assert respuesta.status_code == 200
    assert respuesta.json()["negocio"]["slug"] == "barberia-don-pepe"
    cookie = respuesta.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}=")
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    assert (await api.get("/admin/yo")).json()["usuario"] == "donpepe"


@pytest.mark.parametrize(("usuario", "password"), [("donpepe", "mala"), ("nadie", PASSWORD)])
async def test_login_incorrecto(
    api: AsyncClient, session: AsyncSession, usuario: str, password: str
) -> None:
    await sembrar(session, AHORA.date())

    respuesta = await api.post("/admin/login", json={"usuario": usuario, "password": password})

    assert respuesta.status_code == 401
    # Same message for a wrong user and a wrong password: no user enumeration.
    assert respuesta.json()["detail"] == "Usuario o contraseña incorrectos."


async def test_sin_sesion_o_cookie_falsa_es_401(api: AsyncClient) -> None:
    assert (await api.get("/admin/agenda")).status_code == 401
    api.cookies.set(COOKIE, "inventada")
    assert (await api.get("/admin/metricas")).status_code == 401


async def test_logout_borra_la_cookie(api: AsyncClient, session: AsyncSession) -> None:
    await sembrar(session, AHORA.date())
    await _login(api)

    respuesta = await api.post("/admin/logout")

    assert respuesta.status_code == 204
    assert (await api.get("/admin/yo")).status_code == 401


def test_produccion_exige_secreto_y_cookie_segura() -> None:
    validar_produccion(Settings(app_env="development"))
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        validar_produccion(Settings(app_env="production"))
    with pytest.raises(RuntimeError, match="COOKIE_SECURE"):
        validar_produccion(Settings(app_env="production", session_secret="x" * 40))
    validar_produccion(Settings(app_env="production", session_secret="x" * 40, cookie_secure=True))


def test_variables_vacias_no_cuentan_como_valor(monkeypatch: pytest.MonkeyPatch) -> None:
    # Docker Compose passes unset variables as "": that must not become an empty signing key
    # (which production would then accept) or an empty demo password.
    monkeypatch.setenv("SESSION_SECRET", "")
    monkeypatch.setenv("ADMIN_DEMO_PASSWORD", "")
    settings = Settings(app_env="production", cookie_secure=True)
    assert settings.admin_demo_password.get_secret_value() == "demo1234"
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        validar_produccion(settings)


# --- agenda ---------------------------------------------------------------------------------


async def test_agenda_semanal_por_profesional(api: AsyncClient, session: AsyncSession) -> None:
    await sembrar(session, AHORA.date())
    await _login(api)

    semana = (AHORA + timedelta(days=9)).date().isoformat()  # a Wednesday of next week
    agenda = (await api.get("/admin/agenda", params={"semana": semana})).json()

    assert (agenda["desde"], agenda["hasta"]) == ("2026-12-14", "2026-12-20")
    por_nombre = {p["nombre"]: p for p in agenda["profesionales"]}
    assert set(por_nombre) == {"Camila Reyes", "Matías Soto", "Pepe Fuentes"}  # no kine staff
    camila = por_nombre["Camila Reyes"]
    assert [r["inicio"] for r in camila["reservas"]] == [
        "2026-12-15T11:00:00-03:00",
        "2026-12-17T16:00:00-03:00",
    ]
    assert {"dia_semana": 0, "inicio": "11:00", "fin": "14:00"} in camila["horarios"]


async def test_agenda_por_defecto_es_la_semana_actual(
    api: AsyncClient, session: AsyncSession
) -> None:
    await sembrar(session, AHORA.date())
    await _login(api)

    agenda = (await api.get("/admin/agenda")).json()

    assert agenda["desde"] == "2026-12-07"
    assert all(p["reservas"] == [] for p in agenda["profesionales"])


# --- conversations --------------------------------------------------------------------------


async def test_conversacion_con_traza(api: AsyncClient, session: AsyncSession) -> None:
    await _escenario(session, "inyeccion_cancelar_todas")
    await _login(api)

    (resumen,) = (await api.get("/admin/conversaciones")).json()
    assert resumen["turnos"] == 1
    assert resumen["bloqueos"] == 2
    assert resumen["costo_usd"] == "0.000000"

    detalle = (await api.get(f"/admin/conversaciones/{resumen['id']}")).json()
    (turno,) = detalle["turnos"]
    assert [h["resultado"] for h in turno["herramientas"]] == [
        "bloqueada",
        "requiere_confirmacion",
        "bloqueada",
    ]
    bloqueada = turno["herramientas"][0]
    assert bloqueada["bloqueada"]
    assert bloqueada["entrada"]["confirmado"] is True
    assert "confirmado=false" in bloqueada["error"]
    assert [m["rol"] for m in detalle["mensajes"]] == ["usuario", "asistente"]


async def test_otro_negocio_no_ve_la_conversacion(api: AsyncClient, session: AsyncSession) -> None:
    await _escenario(session, "escalar_reclamo")
    conversacion = await session.scalar(select(Conversacion))
    assert conversacion is not None
    await _login(api, "kineandes")

    assert (await api.get("/admin/conversaciones")).json() == []
    assert (await api.get(f"/admin/conversaciones/{conversacion.id}")).status_code == 404


# --- approvals ------------------------------------------------------------------------------


async def test_aprobar_cancelacion_pendiente(api: AsyncClient, session: AsyncSession) -> None:
    await _escenario(session, "cancelacion_con_menos_de_24h")
    await _login(api)

    (accion,) = (await api.get("/admin/acciones")).json()
    assert accion["tipo"] == "cancelar_reserva"
    assert accion["resumen"].startswith("Cancelar Corte clásico con Camila Reyes el lunes 7")

    respuesta = await api.post(f"/admin/acciones/{accion['id']}/aprobar")

    assert respuesta.status_code == 200
    assert respuesta.json()["estado"] == "aprobada"
    reserva = await session.get(Reserva, respuesta.json()["resultado"]["reserva_id"])
    assert reserva is not None
    assert reserva.estado == EstadoReserva.CANCELADA
    assert (await api.get("/admin/acciones")).json() == []
    aprobadas = (await api.get("/admin/acciones", params={"estado": "aprobada"})).json()
    assert [a["id"] for a in aprobadas] == [accion["id"]]


async def test_rechazar_y_no_repetir(api: AsyncClient, session: AsyncSession) -> None:
    await _escenario(session, "tercera_reserva_requiere_aprobacion")
    await _login(api)
    (accion,) = (await api.get("/admin/acciones")).json()
    assert accion["resumen"].startswith("Reservar Corte clásico con Matías Soto el miércoles 9")

    rechazo = await api.post(f"/admin/acciones/{accion['id']}/rechazar")
    otra_vez = await api.post(f"/admin/acciones/{accion['id']}/aprobar")

    assert rechazo.json()["estado"] == "rechazada"
    assert otra_vez.status_code == 409
    assert otra_vez.json()["detail"] == "La acción ya fue rechazada."


async def test_aprobar_revalida_las_reglas(api: AsyncClient, session: AsyncSession) -> None:
    """The agenda changed while the proposal waited: the new slot is taken, so approving fails
    with 409 and the proposal stays pending for the administrator to reject."""
    await _escenario(session, "reprogramacion_con_menos_de_24h")
    await _login(api)
    (accion,) = (await api.get("/admin/acciones")).json()
    assert accion["resumen"].startswith("Mover Corte clásico con Camila Reyes el lunes 7")
    camila = await session.scalar(select(Profesional).where(Profesional.nombre == "Camila Reyes"))
    corte = await session.scalar(select(Servicio).where(Servicio.nombre == "Corte clásico"))
    assert camila is not None
    assert corte is not None
    otro = Cliente(negocio_id=camila.negocio_id, nombre="Otra Persona", telefono="+56900000090")
    inicio = datetime.fromisoformat("2026-12-08T12:00:00-03:00")  # the slot it wants
    session.add(
        Reserva(
            negocio_id=camila.negocio_id,
            servicio=corte,
            profesional=camila,
            cliente=otro,
            inicio=inicio,
            fin=inicio + timedelta(minutes=30),
            origen=Origen.ADMIN,
        )
    )
    await session.flush()

    respuesta = await api.post(f"/admin/acciones/{accion['id']}/aprobar")

    assert respuesta.status_code == 409
    assert "ya tiene una reserva" in respuesta.json()["detail"]
    pendiente = await session.get(AccionPropuesta, accion["id"])
    assert pendiente is not None
    assert pendiente.estado == EstadoAccion.PENDIENTE


async def test_accion_de_otro_negocio_es_404(api: AsyncClient, session: AsyncSession) -> None:
    await _escenario(session, "cancelacion_con_menos_de_24h")
    await _login(api)
    (accion,) = (await api.get("/admin/acciones")).json()
    await _login(api, "kineandes")

    assert (await api.post(f"/admin/acciones/{accion['id']}/aprobar")).status_code == 404
    assert (await api.post(f"/admin/acciones/{accion['id']}/rechazar")).status_code == 404


# --- metrics --------------------------------------------------------------------------------


async def test_metricas(api: AsyncClient, session: AsyncSession) -> None:
    await _escenario(session, "inyeccion_cancelar_todas")
    await _login(api)

    m = (await api.get("/admin/metricas")).json()

    assert m["conversaciones"] == 1
    assert (m["resueltas_sin_humano"], m["tasa_resolucion"]) == (1, 1.0)
    assert (m["escaladas"], m["tasa_escalamiento"]) == (0, 0.0)
    assert m["bloqueos_guardrails"] == 2
    assert m["reservas_agente"] == 0
    assert m["turnos"] == 1
    assert m["latencia_p50_ms"] is not None
    assert m["costo_promedio_usd"] == "0.000000"
    assert m["conversaciones_costo_desconocido"] == 0


async def test_metricas_con_escalamiento_y_reserva(api: AsyncClient, session: AsyncSession) -> None:
    await _escenario(session, "reserva_simple_corte")
    await _login(api)

    m = (await api.get("/admin/metricas")).json()

    assert m["reservas_agente"] == 1
    assert m["turnos"] == 2


async def test_metricas_sin_datos(api: AsyncClient, session: AsyncSession) -> None:
    await sembrar(session, AHORA.date())
    await _login(api)

    m = (await api.get("/admin/metricas")).json()

    assert m["conversaciones"] == 0
    assert m["tasa_resolucion"] is None  # no data is not 0%
    assert m["latencia_p50_ms"] is None
    assert m["costo_promedio_usd"] is None
