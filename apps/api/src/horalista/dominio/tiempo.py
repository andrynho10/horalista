"""Time helpers. Rule of thumb in this codebase:

- compute and compare in UTC,
- convert to America/Santiago only to read schedules and to show times to people.

Why: adding a timedelta to a datetime that carries a ZoneInfo does *wall-clock* arithmetic in
Python, which gives wrong results across daylight-saving changes. UTC has no such changes.
"""

from datetime import UTC, date, datetime, time, timedelta

from horalista.config import TIMEZONE
from horalista.dominio.errores import CodigoError, ErrorDominio

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = [
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]


def ahora() -> datetime:
    return datetime.now(UTC)


def a_utc(momento: datetime) -> datetime:
    return momento.astimezone(UTC)


def a_local(momento: datetime) -> datetime:
    return momento.astimezone(TIMEZONE)


def local(dia: date, hora: time) -> datetime:
    """A wall-clock time in Santiago on a given date, e.g. (Monday, 10:00)."""
    return datetime.combine(dia, hora, tzinfo=TIMEZONE)


def sumar_minutos(momento: datetime, minutos: int) -> datetime:
    return a_utc(momento) + timedelta(minutes=minutos)


def exigir_zona_horaria(momento: datetime, campo: str) -> None:
    if momento.tzinfo is None or momento.utcoffset() is None:
        raise ErrorDominio(
            CodigoError.FECHA_INVALIDA,
            f"La fecha '{campo}' debe incluir zona horaria (por ejemplo 2030-03-04T10:00-03:00).",
        )


def describir_fecha(momento: datetime) -> str:
    """'lunes 4 de marzo'"""
    m = a_local(momento)
    return f"{DIAS[m.weekday()]} {m.day} de {MESES[m.month - 1]}"


def describir_hora(momento: datetime) -> str:
    """'10:00'"""
    return a_local(momento).strftime("%H:%M")


def describir_momento(momento: datetime) -> str:
    """'lunes 4 de marzo a las 10:00'"""
    return f"{describir_fecha(momento)} a las {describir_hora(momento)}"
