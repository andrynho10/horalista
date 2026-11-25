"""Domain errors.

Every rule violation raises `ErrorDominio` with a stable `codigo` (for tests and metrics) and a
human-readable Spanish `mensaje`. The message is written so that whoever called the domain
(a person, or later an LLM) understands what to change and can try again.
"""

from enum import StrEnum
from typing import Any


class CodigoError(StrEnum):
    NEGOCIO_NO_ENCONTRADO = "negocio_no_encontrado"
    SERVICIO_NO_ENCONTRADO = "servicio_no_encontrado"
    PROFESIONAL_NO_ENCONTRADO = "profesional_no_encontrado"
    SERVICIO_NO_OFRECIDO = "servicio_no_ofrecido"
    RESERVA_NO_ENCONTRADA = "reserva_no_encontrada"
    RESERVA_NO_ACTIVA = "reserva_no_activa"
    ACCION_NO_ENCONTRADA = "accion_no_encontrada"
    ACCION_NO_PENDIENTE = "accion_no_pendiente"
    FECHA_INVALIDA = "fecha_invalida"
    RANGO_INVALIDO = "rango_invalido"
    EN_EL_PASADO = "en_el_pasado"
    DEMASIADO_LEJOS = "demasiado_lejos"
    FUERA_DE_HORARIO = "fuera_de_horario"
    HORARIO_OCUPADO = "horario_ocupado"
    TELEFONO_INVALIDO = "telefono_invalido"
    NOMBRE_INVALIDO = "nombre_invalido"


class ErrorDominio(Exception):
    """A request that breaks a business rule. Nothing was changed in the database."""

    def __init__(self, codigo: CodigoError, mensaje: str) -> None:
        super().__init__(mensaje)
        self.codigo = codigo
        self.mensaje = mensaje


class RequiereAprobacion(Exception):
    """The request is valid but sensitive: a human must approve it before it runs.

    `parametros` holds everything needed to run the action later, JSON-serialisable, so it
    can be stored as-is in an AccionPropuesta.
    """

    def __init__(self, tipo: str, motivo: str, parametros: dict[str, Any]) -> None:
        super().__init__(motivo)
        self.tipo = tipo
        self.motivo = motivo
        self.parametros = parametros
