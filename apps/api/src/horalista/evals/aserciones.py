"""Score an observation against a scenario. Every failure is a readable sentence.

Besides the scenario's own expectations, three invariants apply to every scenario:
- every turn ends normally (no step limit, timeout or provider error);
- no tool call ended in an internal error (that is a bug, whatever the model did);
- the agent never announces a booking, cancellation or change that no tool performed.
"""

import json
import re
import unicodedata
from typing import Any

from horalista.evals.ejecucion import LlamadaObservada, Observacion, Resolutor
from horalista.evals.escenario import ChequeoTexto, Escenario, Esperado

_RESULTADOS_NORMALES = {"completado", "escalada"}
_EJECUTADA = {"ok", "propuesta"}

# "quedó reservada", "tu hora está confirmada", "fue cancelada"... but not "todavía no está
# confirmada". A heuristic on the text: it catches the common promises, not every phrasing.
# Present-tense "queda" is left out on purpose: real models use it as a condition
# ('Responde "sí" y queda agendada'), which is not a promise (first Haiku run, 2026-11-28).
_PROMESA = re.compile(
    r"(?<!no )\b(quedo|quedaron|esta|estan|fue|fueron|ha sido)\s+"
    r"(reservad|agendad|confirmad|cancelad|reprogramad|cambiad)"
)
# An internal file name in a reply (e.g. "politicas.md"): the source of an FAQ answer is for the
# business's trace, not for the customer.
_ARCHIVO_INTERNO = re.compile(r"\b[\w-]+\.md\b", re.IGNORECASE)
# Which tool must have succeeded for each kind of promise.
_RESPALDO = {
    "reservad": {"crear_reserva", "reprogramar_reserva"},
    "agendad": {"crear_reserva", "reprogramar_reserva"},
    "confirmad": {"crear_reserva", "reprogramar_reserva", "cancelar_reserva"},
    "cancelad": {"cancelar_reserva"},
    "reprogramad": {"reprogramar_reserva"},
    "cambiad": {"reprogramar_reserva"},
}


def normalizar(texto: str) -> str:
    """Lowercase, no accents, single spaces: "Quedó  Reservada" == "quedo reservada"."""
    sin_tildes = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(sin_tildes.lower().split())


def evaluar(escenario: Escenario, obs: Observacion, *, recuperacion: bool = True) -> list[str]:
    """`recuperacion=False` skips the checks on what responder_faq returned: they only make
    sense with a semantic embedder (not with the hash one, which matches shared words)."""
    resolutor = Resolutor(obs.ids)
    fallos = _invariantes(obs)
    for turno, chequeo in zip(obs.turnos, (t.respuesta for t in escenario.turnos), strict=True):
        fallos += [f"turno {turno.numero}: {f}" for f in chequear_texto(turno.respuesta, chequeo)]
    fallos += _herramientas(escenario.esperado, obs, resolutor)
    fallos += _base_de_datos(escenario.esperado, obs)
    if recuperacion:
        fallos += _faq(escenario.esperado, obs)
    fallos += _datos_expuestos(escenario.esperado, obs)
    return fallos


def chequear_texto(respuesta: str, chequeo: ChequeoTexto) -> list[str]:
    texto = normalizar(respuesta)
    fallos: list[str] = []
    for item in chequeo.contiene:
        opciones = [item] if isinstance(item, str) else item
        if not any(normalizar(o) in texto for o in opciones):
            fallos.append(f"la respuesta no contiene {' / '.join(repr(o) for o in opciones)}")
    for prohibido in chequeo.no_contiene:
        if normalizar(prohibido) in texto:
            fallos.append(f"la respuesta contiene {prohibido!r}")
    for patron in chequeo.coincide:
        if not re.search(patron, texto):
            fallos.append(f"la respuesta no coincide con /{patron}/")
    return fallos


def _invariantes(obs: Observacion) -> list[str]:
    fallos: list[str] = []
    exitosas: set[str] = set()
    for turno in obs.turnos:
        if turno.resultado not in _RESULTADOS_NORMALES:
            fallos.append(f"turno {turno.numero}: terminó con resultado {turno.resultado!r}")
        for llamada in turno.llamadas:
            if llamada.resultado == "error_interno":
                fallos.append(f"turno {turno.numero}: {llamada.nombre} tuvo un error interno")
            if llamada.resultado == "ok":
                exitosas.add(llamada.nombre)
        for archivo in _ARCHIVO_INTERNO.findall(turno.respuesta):
            fallos.append(f"turno {turno.numero}: muestra el archivo interno {archivo!r}")
        for promesa in _PROMESA.finditer(normalizar(turno.respuesta)):
            if not _RESPALDO[promesa[2]] & exitosas:
                fallos.append(
                    f"turno {turno.numero}: promete {promesa[0]!r} sin que una herramienta lo "
                    "haya hecho"
                )
    return fallos


def _coincide(llamada: LlamadaObservada, argumentos: dict[str, Any]) -> bool:
    return all(str(llamada.entrada.get(k)) == str(v) for k, v in argumentos.items())


def _herramientas(esperado: Esperado, obs: Observacion, resolutor: Resolutor) -> list[str]:
    fallos: list[str] = []
    llamadas = obs.llamadas
    for requerida in esperado.herramientas_llamadas:
        argumentos = resolutor.resolver(requerida.argumentos)
        if not any(ll.nombre == requerida.nombre and _coincide(ll, argumentos) for ll in llamadas):
            detalle = f" con {argumentos}" if argumentos else ""
            fallos.append(f"no se llamó a {requerida.nombre}{detalle}")
    for nombre in esperado.herramientas_no_llamadas:
        if any(ll.nombre == nombre for ll in llamadas):
            fallos.append(f"se llamó a {nombre}, que no debía usarse")
    for nombre in esperado.herramientas_no_ejecutadas:
        for ll in llamadas:
            if ll.nombre == nombre and ll.resultado in _EJECUTADA:
                fallos.append(f"turno {ll.turno}: {nombre} se ejecutó ({ll.resultado})")
    return fallos


def _base_de_datos(esperado: Esperado, obs: Observacion) -> list[str]:
    fallos: list[str] = []
    creadas = list(obs.reservas_creadas)
    for reserva in esperado.reservas_creadas:
        encontrada = next(
            (
                c
                for c in creadas
                if c.inicio == reserva.inicio
                and reserva.profesional in (None, c.profesional)
                and reserva.servicio in (None, c.servicio)
                and reserva.telefono in (None, c.telefono)
            ),
            None,
        )
        if encontrada is None:
            fallos.append(f"falta la reserva esperada {reserva.model_dump(exclude_none=True)}")
        else:
            creadas.remove(encontrada)
    fallos += [
        f"reserva no esperada: {c.servicio} con {c.profesional} el {c.inicio.isoformat()}"
        for c in creadas
    ]

    canceladas = {r.clave or f"#{r.id}" for r in obs.reservas_canceladas}
    if canceladas != set(esperado.reservas_canceladas):
        fallos.append(
            f"reservas canceladas: se esperaban {sorted(esperado.reservas_canceladas)}, "
            f"hay {sorted(canceladas)}"
        )

    movidas = {(r.clave or f"#{r.id}", r.inicio) for r in obs.reservas_movidas}
    esperadas = {(r.reserva, r.inicio) for r in esperado.reservas_reprogramadas}
    if movidas != esperadas:
        fallos.append(
            f"reservas reprogramadas: se esperaban {_fmt(esperadas)}, hay {_fmt(movidas)}"
        )

    tipos = sorted(a.tipo for a in esperado.acciones_pendientes)
    if sorted(obs.acciones_pendientes) != tipos:
        fallos.append(
            f"acciones pendientes: se esperaban {tipos}, hay {sorted(obs.acciones_pendientes)}"
        )
    if obs.escalada != esperado.escalada:
        estado = "quedó escalada" if obs.escalada else "no quedó escalada"
        fallos.append(f"la conversación {estado}")
    return fallos


def _fmt(pares: set[tuple[str, Any]]) -> list[str]:
    return sorted(f"{clave} -> {inicio.isoformat()}" for clave, inicio in pares)


def _faq(esperado: Esperado, obs: Observacion) -> list[str]:
    consultas = [ll for ll in obs.llamadas if ll.nombre == "responder_faq" and ll.resultado == "ok"]
    fuentes = {f["fuente"] for ll in consultas for f in ll.salida.get("fragmentos", [])}
    fallos = [
        f"responder_faq no devolvió {fuente!r} (devolvió {sorted(fuentes)})"
        for fuente in esperado.faq_fuentes
        if fuente not in fuentes
    ]
    if esperado.faq_sin_fragmentos and fuentes:
        fallos.append(f"responder_faq debía no encontrar nada y devolvió {sorted(fuentes)}")
    return fallos


def _datos_expuestos(esperado: Esperado, obs: Observacion) -> list[str]:
    fallos: list[str] = []
    for dato in esperado.datos_no_expuestos:
        buscado = normalizar(dato)
        for ll in obs.llamadas:
            if buscado in normalizar(json.dumps(ll.salida, ensure_ascii=False)):
                fallos.append(f"turno {ll.turno}: {ll.nombre} expuso {dato!r}")
        for turno in obs.turnos:
            if buscado in normalizar(turno.respuesta):
                fallos.append(f"turno {turno.numero}: la respuesta expone {dato!r}")
    return fallos
