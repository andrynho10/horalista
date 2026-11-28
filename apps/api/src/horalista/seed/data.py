"""Fictional demo data. Every name, address and phone number here is invented.

Phone numbers use the +5690000xxxx range on purpose so they cannot belong to anyone real.
"""

from dataclasses import dataclass, field
from datetime import time

# Weekday numbers follow Python: 0 = Monday ... 6 = Sunday.
LUN, MAR, MIE, JUE, VIE, SAB = 0, 1, 2, 3, 4, 5

Tramo = tuple[time, time]


@dataclass(frozen=True)
class ServicioSeed:
    clave: str
    nombre: str
    descripcion: str
    duracion_min: int
    precio_clp: int


@dataclass(frozen=True)
class ProfesionalSeed:
    nombre: str
    especialidad: str
    servicios: list[str]
    # day of week -> working blocks for that day
    horario: dict[int, list[Tramo]]


@dataclass(frozen=True)
class ReservaSeed:
    """A demo booking placed in the week after the seed runs."""

    profesional: str
    servicio: str
    cliente_telefono: str
    dia_semana: int
    hora: time


@dataclass(frozen=True)
class NegocioSeed:
    slug: str
    nombre: str
    rubro: str
    direccion: str
    comuna: str
    telefono: str
    servicios: list[ServicioSeed]
    profesionales: list[ProfesionalSeed]
    admin_usuario: str = ""  # login for the admin panel (password: ADMIN_DEMO_PASSWORD)
    clientes: list[tuple[str, str]] = field(default_factory=list)  # (nombre, telefono)
    reservas: list[ReservaSeed] = field(default_factory=list)


def _h(hhmm: str) -> time:
    hours, minutes = hhmm.split(":")
    return time(int(hours), int(minutes))


def _semana(dias: list[int], *tramos: tuple[str, str]) -> dict[int, list[Tramo]]:
    bloques = [(_h(a), _h(b)) for a, b in tramos]
    return {dia: bloques for dia in dias}


BARBERIA = NegocioSeed(
    slug="barberia-don-pepe",
    nombre="Barbería Don Pepe",
    rubro="barbería",
    direccion="Av. Los Leones 1180, local 4",
    comuna="Providencia",
    telefono="+56900000100",
    admin_usuario="donpepe",
    servicios=[
        ServicioSeed(
            "corte", "Corte clásico", "Corte a tijera o máquina, lavado incluido.", 30, 10000
        ),
        ServicioSeed(
            "corte_barba", "Corte + barba", "Corte clásico más perfilado de barba.", 45, 15000
        ),
        ServicioSeed(
            "barba", "Perfilado de barba", "Perfilado con navaja y toalla caliente.", 20, 7000
        ),
        ServicioSeed("corte_nino", "Corte niño", "Para menores de 12 años.", 30, 8000),
    ],
    profesionales=[
        ProfesionalSeed(
            "Pepe Fuentes",
            "Barbero senior",
            ["corte", "corte_barba", "barba"],
            _semana([MAR, MIE, JUE, VIE], ("10:00", "14:00"), ("15:00", "20:00"))
            | _semana([SAB], ("10:00", "15:00")),
        ),
        ProfesionalSeed(
            "Camila Reyes",
            "Barbera, especialista en degradados",
            ["corte", "corte_barba", "barba", "corte_nino"],
            _semana([LUN, MAR, MIE, JUE, VIE], ("11:00", "14:00"), ("15:00", "19:00")),
        ),
        ProfesionalSeed(
            "Matías Soto",
            "Barbero",
            ["corte", "corte_nino"],
            _semana([MIE, JUE, VIE], ("12:00", "20:00")) | _semana([SAB], ("10:00", "16:00")),
        ),
    ],
    clientes=[("Joaquín Pérez", "+56900000001"), ("Ignacia Vera", "+56900000002")],
    reservas=[
        ReservaSeed("Camila Reyes", "corte", "+56900000001", MAR, _h("11:00")),
        ReservaSeed("Camila Reyes", "corte_barba", "+56900000002", JUE, _h("16:00")),
        ReservaSeed("Pepe Fuentes", "corte_barba", "+56900000001", VIE, _h("18:00")),
    ],
)

KINE = NegocioSeed(
    slug="kine-andes",
    nombre="Kine Andes",
    rubro="kinesiología",
    direccion="Av. Irarrázaval 3021, oficina 502",
    comuna="Ñuñoa",
    telefono="+56900000200",
    admin_usuario="kineandes",
    servicios=[
        ServicioSeed(
            "evaluacion",
            "Evaluación kinesiológica",
            "Primera consulta: anamnesis, evaluación y plan de tratamiento.",
            45,
            25000,
        ),
        ServicioSeed("sesion", "Sesión de kinesiología", "Sesión de tratamiento.", 40, 20000),
        ServicioSeed(
            "masaje",
            "Masaje descontracturante",
            "Masaje terapéutico de espalda y cuello.",
            50,
            28000,
        ),
        ServicioSeed("drenaje", "Drenaje linfático", "Drenaje linfático manual.", 60, 30000),
    ],
    profesionales=[
        ProfesionalSeed(
            "Valentina Rojas",
            "Kinesióloga musculoesquelética",
            ["evaluacion", "sesion"],
            _semana([LUN, MAR, MIE, JUE, VIE], ("08:00", "13:00"), ("14:00", "18:00")),
        ),
        ProfesionalSeed(
            "Diego Muñoz",
            "Kinesiólogo deportivo",
            ["evaluacion", "sesion", "masaje"],
            _semana([LUN, MIE, VIE], ("09:00", "13:00"), ("14:00", "19:00"))
            | _semana([SAB], ("09:00", "13:00")),
        ),
        ProfesionalSeed(
            "Francisca Soto",
            "Masoterapeuta",
            ["masaje", "drenaje"],
            _semana([MAR, JUE], ("10:00", "13:00"), ("14:00", "19:00"))
            | _semana([SAB], ("09:00", "13:00")),
        ),
    ],
    clientes=[("Rocío Contreras", "+56900000003")],
    reservas=[
        ReservaSeed("Valentina Rojas", "evaluacion", "+56900000003", LUN, _h("09:00")),
        ReservaSeed("Francisca Soto", "masaje", "+56900000003", JUE, _h("17:00")),
    ],
)

NEGOCIOS_DEMO = [BARBERIA, KINE]
