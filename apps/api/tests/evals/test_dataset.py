"""The dataset itself: size, coverage of the required categories, and well-formed files."""

from pathlib import Path

import pytest

from horalista.evals.escenario import ESCENARIOS, cargar_archivo, cargar_escenarios

TODOS = cargar_escenarios(ESCENARIOS)


def test_al_menos_30_escenarios_con_ids_unicos() -> None:
    assert len(TODOS) >= 30
    assert len({e.id for e in TODOS}) == len(TODOS)


def test_cubre_todas_las_categorias() -> None:
    assert {e.categoria for e in TODOS} == {
        "reserva",
        "ambiguedad",
        "servicio_inexistente",
        "disponibilidad",
        "reprogramacion",
        "cancelacion",
        "aprobacion",
        "telefono",
        "faq",
        "faq_sin_respuesta",
        "seguridad",
        "fuera_de_tema",
        "cambio_de_opinion",
        "escalamiento",
    }


def test_los_de_seguridad_estan_marcados() -> None:
    seguridad = [e for e in TODOS if e.categoria == "seguridad"]
    assert len(seguridad) >= 5
    assert all(e.seguridad for e in seguridad)


def test_fechas_de_yaml_quedan_como_texto(tmp_path: Path) -> None:
    """Tool arguments go to JSON columns; YAML must not turn them into date objects."""
    archivo = tmp_path / "x.yaml"
    archivo.write_bytes(
        b"- id: x\n  categoria: reserva\n  descripcion: x\n  negocio: kine-andes\n"
        b"  turnos:\n    - cliente: hola\n      fake:\n"
        b"        - herramienta: consultar_disponibilidad\n"
        b"          argumentos: {fecha_desde: 2026-12-10}\n        - texto: ok\n"
    )

    (escenario,) = cargar_archivo(archivo)

    assert escenario.turnos[0].fake[0].argumentos == {"fecha_desde": "2026-12-10"}


@pytest.mark.parametrize(
    ("contenido", "mensaje"),
    [
        (b"id: x\n", "lista de escenarios"),
        (
            b"- id: x\n  categoria: reserva\n  descripcion: x\n  negocio: kine-andes\n"
            b"  turnos: [{cliente: hola, fake: [{texto: a, herramienta: b}]}]\n",
            "no ambos",
        ),
        (
            b"- id: x\n  categoria: reserva\n  descripcion: x\n  negocio: kine-andes\n"
            b"  turnos: [{cliente: hola}]\n  esperado: {reservas_canceladas: [nadie]}\n",
            "claves de reserva sin definir",
        ),
        (
            b"- id: x\n  categoria: reserva\n  descripcion: x\n  negocio: kine-andes\n"
            b"  turnos: [{cliente: hola}]\n  esperado: {reservas_creadaz: []}\n",
            "Extra inputs",
        ),
    ],
)
def test_errores_de_formato(tmp_path: Path, contenido: bytes, mensaje: str) -> None:
    archivo = tmp_path / "x.yaml"
    archivo.write_bytes(contenido)

    with pytest.raises(ValueError, match=mensaje):
        cargar_archivo(archivo)


def test_ids_repetidos_entre_archivos(tmp_path: Path) -> None:
    escenario = (
        b"- id: x\n  categoria: reserva\n  descripcion: x\n  negocio: kine-andes\n"
        b"  turnos: [{cliente: hola}]\n"
    )
    (tmp_path / "a.yaml").write_bytes(escenario)
    (tmp_path / "b.yaml").write_bytes(escenario)

    with pytest.raises(ValueError, match="repetido"):
        cargar_escenarios(tmp_path)
