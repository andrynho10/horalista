import pytest

from horalista.dominio.errores import CodigoError, ErrorDominio
from horalista.dominio.telefono import normalizar_telefono, validar_nombre


@pytest.mark.parametrize(
    "entrada",
    [
        "+56912345678",
        "+56 9 1234 5678",
        "56912345678",
        "912345678",
        "9 1234 5678",
        "9-1234-5678",
        "(+56) 9 1234-5678",
        "0056912345678",
    ],
)
def test_common_ways_of_typing_a_mobile_are_normalised(entrada: str) -> None:
    assert normalizar_telefono(entrada) == "+56912345678"


@pytest.mark.parametrize(
    "entrada",
    [
        "",
        "12345678",  # 8 digits, missing the leading 9
        "+56212345678",  # Santiago landline, not a mobile
        "+5691234567",  # one digit short
        "+569123456789",  # one digit long
        "812345678",  # 9 digits but not starting with 9
        "+54912345678",  # Argentina
        "hola",
    ],
)
def test_invalid_phones_are_rejected(entrada: str) -> None:
    with pytest.raises(ErrorDominio) as error:
        normalizar_telefono(entrada)
    assert error.value.codigo == CodigoError.TELEFONO_INVALIDO


def test_name_whitespace_is_collapsed() -> None:
    assert validar_nombre("  Juan   Pérez ") == "Juan Pérez"


@pytest.mark.parametrize("nombre", ["", " ", "J", "x" * 81])
def test_names_out_of_bounds_are_rejected(nombre: str) -> None:
    with pytest.raises(ErrorDominio) as error:
        validar_nombre(nombre)
    assert error.value.codigo == CodigoError.NOMBRE_INVALIDO
