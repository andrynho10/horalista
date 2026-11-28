"""Estimated cost of a turn in USD.

Prices are USD per million tokens (input, output), Anthropic first-party list prices as of
November 2026. Models not listed return None: an unknown cost is reported as unknown, never as 0.
Update this table when prices change; it is the only place they live.
"""

from decimal import Decimal

from horalista.agente.tipos import Uso

PRECIOS_POR_MILLON: dict[str, tuple[Decimal, Decimal]] = {
    "claude-opus-5-5": (Decimal("4.00"), Decimal("20.00")),
    "claude-sonnet-5-5": (Decimal("2.00"), Decimal("10.00")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "fake-guion": (Decimal(0), Decimal(0)),
    "fake": (Decimal(0), Decimal(0)),
}
# Prompt caching multipliers on the input price: reads are cheap, 5-minute writes cost extra.
FACTOR_CACHE_LECTURA = Decimal("0.1")
FACTOR_CACHE_ESCRITURA = Decimal("1.25")
UN_MILLON = Decimal(1_000_000)


def costo_usd(modelo: str, uso: Uso) -> Decimal | None:
    precios = PRECIOS_POR_MILLON.get(modelo)
    if precios is None:
        return None
    entrada, salida = precios
    total = (
        uso.tokens_entrada * entrada
        + uso.tokens_cache_lectura * entrada * FACTOR_CACHE_LECTURA
        + uso.tokens_cache_escritura * entrada * FACTOR_CACHE_ESCRITURA
        + uso.tokens_salida * salida
    ) / UN_MILLON
    return total.quantize(Decimal("0.000001"))
