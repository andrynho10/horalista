"""Chilean mobile phone numbers, normalised to E.164: +569XXXXXXXX."""

import re

from horalista.dominio.errores import CodigoError, ErrorDominio

_MENSAJE = "El teléfono debe ser un celular chileno, por ejemplo +56 9 1234 5678."


def normalizar_telefono(texto: str) -> str:
    """Accept the ways people actually type numbers ("9 1234 5678", "+56 9-1234-5678",
    "0056912345678") and return one canonical form, so the same customer is always found."""
    digitos = re.sub(r"\D", "", texto)
    if digitos.startswith("00"):
        digitos = digitos[2:]
    if len(digitos) == 9 and digitos.startswith("9"):
        digitos = "56" + digitos
    if len(digitos) == 11 and digitos.startswith("569"):
        return "+" + digitos
    raise ErrorDominio(CodigoError.TELEFONO_INVALIDO, _MENSAJE)


def validar_nombre(nombre: str) -> str:
    limpio = " ".join(nombre.split())
    if not 2 <= len(limpio) <= 80:
        raise ErrorDominio(
            CodigoError.NOMBRE_INVALIDO, "Necesito el nombre del cliente (entre 2 y 80 caracteres)."
        )
    return limpio
