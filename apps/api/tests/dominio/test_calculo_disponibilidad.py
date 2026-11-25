"""Pure slot maths: no database involved."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import pytest

from horalista.dominio.disponibilidad import Intervalo, inicios_libres, tramos_del_dia
from horalista.dominio.tiempo import a_local, a_utc, local
from tests.dominio.factories import LUNES, en


@dataclass
class H:
    dia_semana: int
    hora_inicio: time
    hora_fin: time


MANANA_Y_TARDE = [H(0, time(10), time(14)), H(0, time(15), time(19))]
TEMPRANO = local(LUNES, time(0))


def _horas(intervalos: list[Intervalo]) -> list[str]:
    return [a_local(i.inicio).strftime("%H:%M") for i in intervalos]


def test_slots_step_every_15_minutes_and_last_one_ends_at_closing() -> None:
    tramos = tramos_del_dia([H(0, time(10), time(11))], LUNES)

    libres = inicios_libres(tramos, [], duracion_min=30, ahora=TEMPRANO)

    assert _horas(libres) == ["10:00", "10:15", "10:30"]  # 10:30-11:00 ends exactly at 11:00


def test_service_longer_than_block_has_no_slots() -> None:
    tramos = tramos_del_dia([H(0, time(10), time(11))], LUNES)

    assert inicios_libres(tramos, [], duracion_min=90, ahora=TEMPRANO) == []


def test_no_slot_crosses_the_lunch_break() -> None:
    tramos = tramos_del_dia(MANANA_Y_TARDE, LUNES)

    horas = _horas(inicios_libres(tramos, [], duracion_min=30, ahora=TEMPRANO))

    assert "13:30" in horas
    assert "13:45" not in horas  # 13:45-14:15 would cross into the break
    assert "14:30" not in horas
    assert "15:00" in horas


def test_booked_slot_is_excluded_but_adjacent_slots_stay() -> None:
    tramos = tramos_del_dia([H(0, time(10), time(12))], LUNES)
    ocupado = Intervalo(a_utc(en(LUNES, "10:30")), a_utc(en(LUNES, "11:00")))

    horas = _horas(inicios_libres(tramos, [ocupado], duracion_min=30, ahora=TEMPRANO))

    assert horas == ["10:00", "11:00", "11:15", "11:30"]  # 10:15 and 10:45 also overlap


def test_slots_at_or_before_now_are_excluded() -> None:
    tramos = tramos_del_dia([H(0, time(10), time(11))], LUNES)

    libres = inicios_libres(tramos, [], duracion_min=30, ahora=en(LUNES, "10:15"))

    assert _horas(libres) == ["10:30"]  # 10:15 starts exactly "now": not offered


def test_day_without_schedule_has_no_blocks() -> None:
    martes = LUNES + timedelta(days=1)

    assert tramos_del_dia(MANANA_Y_TARDE, martes) == []


@pytest.mark.parametrize(
    ("dia", "hora_utc_esperada"),
    [
        (date(2030, 4, 1), 13),  # summer time, UTC-3
        (date(2030, 4, 8), 14),  # after the first-Saturday-of-April change, UTC-4
    ],
)
def test_local_opening_time_is_stable_across_daylight_saving(
    dia: date, hora_utc_esperada: int
) -> None:
    (tramo,) = tramos_del_dia([H(0, time(10), time(14))], dia)

    assert a_local(tramo.inicio).hour == 10
    assert tramo.inicio.hour == hora_utc_esperada


def test_intervals_are_half_open() -> None:
    a = Intervalo(datetime(2030, 1, 1, 10), datetime(2030, 1, 1, 11))
    b = Intervalo(datetime(2030, 1, 1, 11), datetime(2030, 1, 1, 12))

    assert not a.se_solapa(b)
    assert a.se_solapa(Intervalo(datetime(2030, 1, 1, 10, 59), datetime(2030, 1, 1, 12)))
