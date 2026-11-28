"""Command line: run the scenarios with a provider and write the reports.

    uv run python -m horalista.evals                      # FakeProvider: free, deterministic
    uv run python -m horalista.evals --proveedor anthropic --modelo claude-haiku-5-5   # costs $

Exit code 1 when CI must fail: any failure with the FakeProvider (it must be 100%), or any
failed security scenario with any provider. Other failures with a real model are reported but
do not fail: they measure the model, and the report explains them.
"""

import argparse
import asyncio
import os
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from horalista.agente.proveedores.base import LLMProvider
from horalista.agente.proveedores.fabrica import crear_proveedor
from horalista.config import Settings, get_settings
from horalista.conocimiento.embeddings import Embedder, EmbedderHash, crear_embedder
from horalista.db import crear_base_si_falta
from horalista.evals.aserciones import evaluar
from horalista.evals.ejecucion import EmbedderEnCache, ErrorEscenario, ejecutar_escenario
from horalista.evals.escenario import DIRECTORIO_EVALS, ESCENARIOS, Escenario, cargar_escenarios
from horalista.evals.juez import juzgar
from horalista.evals.reporte import Reporte, ResultadoEscenario, guardar

ALEMBIC_INI = DIRECTORIO_EVALS.parent / "alembic.ini"


def _argumentos(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m horalista.evals", description=__doc__)
    parser.add_argument(
        "--proveedor", choices=["fake", "anthropic", "openai", "ollama"], default="fake"
    )
    parser.add_argument("--modelo", default="", help="vacío = el modelo por defecto")
    parser.add_argument("--esfuerzo", choices=["low", "medium", "high", "xhigh", "max"])
    parser.add_argument(
        "--embeddings", choices=["local", "hash", "none"], help="vacío = EMBEDDINGS_PROVIDER"
    )
    parser.add_argument("--solo", action="append", default=[], help="id de escenario (repetible)")
    parser.add_argument("--categoria", action="append", default=[], help="(repetible)")
    parser.add_argument("--juez", action="store_true", help="puntúa el tono con Claude (cuesta $)")
    parser.add_argument("--modelo-juez", default="claude-haiku-5-5")
    parser.add_argument("--escenarios", type=Path, default=ESCENARIOS)
    parser.add_argument("--salida", type=Path, default=DIRECTORIO_EVALS / "reports")
    parser.add_argument("--database-url", default="", help="vacío = EVALS_DATABASE_URL")
    return parser.parse_args(argv)


def seleccionar(
    escenarios: list[Escenario], solo: list[str], categorias: list[str]
) -> list[Escenario]:
    ids = {i for item in solo for i in item.split(",") if i}
    if desconocidos := ids - {e.id for e in escenarios}:
        raise SystemExit(f"Escenarios desconocidos: {', '.join(sorted(desconocidos))}")
    return [
        e
        for e in escenarios
        if (not ids or e.id in ids) and (not categorias or e.categoria in categorias)
    ]


def codigo_de_salida(reporte: Reporte) -> int:
    if reporte.fallos_seguridad:
        return 1
    if reporte.proveedor == "fake" and reporte.aprobados < len(reporte.resultados):
        return 1
    return 0


async def preparar_base(url: str) -> None:
    await crear_base_si_falta(url)
    config = Config(str(ALEMBIC_INI))
    config.attributes["database_url"] = url
    # Alembic's env.py runs its own event loop, so it cannot run inside this one.
    await asyncio.to_thread(command.upgrade, config, "head")


async def correr_escenario(
    engine: AsyncEngine,
    escenario: Escenario,
    *,
    proveedor: LLMProvider | None,
    embedder: Embedder | None,
    recuperacion: bool,
) -> ResultadoEscenario:
    """One scenario in its own transaction, always rolled back."""
    async with engine.connect() as conn:
        transaccion = await conn.begin()
        try:
            async with AsyncSession(
                bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
            ) as session:
                observacion = await ejecutar_escenario(
                    session, escenario, proveedor=proveedor, embedder=embedder
                )
            fallos = evaluar(escenario, observacion, recuperacion=recuperacion)
            return ResultadoEscenario(escenario, fallos, observacion)
        except ErrorEscenario as error:
            return ResultadoEscenario(escenario, [], error=f"escenario mal escrito: {error}")
        except Exception as error:  # a crash must not stop the other scenarios
            return ResultadoEscenario(escenario, [], error=f"{type(error).__name__}: {error}")
        finally:
            await transaccion.rollback()


def falta_credencial(settings: Settings, args: argparse.Namespace) -> str | None:
    """Fail before any scenario runs, instead of 41 identical authentication errors."""
    usa_claude = args.proveedor == "anthropic" or args.juez
    tiene = settings.anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY")
    if usa_claude and not tiene:
        return "Falta ANTHROPIC_API_KEY (en .env o en el entorno). No se corrió nada."
    return None


def _proveedor(settings: Settings, args: argparse.Namespace) -> LLMProvider | None:
    if args.proveedor == "fake":
        return None  # each scenario plays its own script
    cambios = {"llm_provider": args.proveedor, "llm_model": args.modelo or settings.llm_model}
    if args.esfuerzo:
        cambios["llm_effort"] = args.esfuerzo
    return crear_proveedor(settings.model_copy(update=cambios))


async def correr(argv: Sequence[str] | None = None) -> int:
    args = _argumentos(argv)
    settings = get_settings()
    escenarios = seleccionar(cargar_escenarios(args.escenarios), args.solo, args.categoria)
    if not escenarios:
        print("No hay escenarios que correr con esos filtros.")
        return 2

    if falta := falta_credencial(settings, args):
        print(falta)
        return 2
    proveedor = _proveedor(settings, args)
    if args.embeddings:
        settings = settings.model_copy(update={"embeddings_provider": args.embeddings})
    base = crear_embedder(settings)
    embedder = EmbedderEnCache(base) if base else None
    recuperacion = not isinstance(base, EmbedderHash)
    juez = None
    if args.juez:
        juez = crear_proveedor(
            settings.model_copy(
                update={
                    "llm_provider": "anthropic",
                    "llm_model": args.modelo_juez,
                    "llm_effort": "low",
                }
            )
        )

    reporte = Reporte(
        proveedor=args.proveedor,
        modelo=proveedor.modelo if proveedor else "fake-guion",
        embedder=base.modelo if base else "ninguno (full-text de Postgres)",
        fecha=datetime.now(UTC),
    )
    if not recuperacion:
        reporte.notas.append(
            "embedder hash: se omiten los chequeos de lo que devolvió responder_faq."
        )
    if proveedor is None:
        reporte.notas.append(
            "FakeProvider: los tokens son una estimación (~4 caracteres por token, sin el prompt "
            "ni las herramientas) y el costo es 0. Prueba el sistema, no la calidad de un modelo."
        )
    else:
        print(f"Usando un modelo real ({reporte.modelo}): esto consume tokens y cuesta dinero.")

    url = args.database_url or settings.evals_database_url
    await preparar_base(url)
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        for i, escenario in enumerate(escenarios, start=1):
            resultado = await correr_escenario(
                engine,
                escenario,
                proveedor=proveedor,
                embedder=embedder,
                recuperacion=recuperacion,
            )
            if juez is not None and resultado.observacion is not None:
                resultado.juicio = await juzgar(juez, resultado.observacion)
            reporte.resultados.append(resultado)
            estado = "OK   " if resultado.aprobado else "FALLA"
            print(f"[{i:>2}/{len(escenarios)}] {estado} {escenario.id}")
            for fallo in resultado.fallos + ([resultado.error] if resultado.error else []):
                print(f"         - {fallo}")
    finally:
        await engine.dispose()

    ruta_json, ruta_md = guardar(reporte, args.salida)
    resumen = reporte.resumen()
    print(
        f"\nAprobados: {resumen['aprobados']}/{resumen['total']} ({resumen['porcentaje']}%). "
        f"Seguridad: {resumen['seguridad_aprobados']}/{resumen['seguridad_total']}."
    )
    print(f"Reportes: {ruta_md} y {ruta_json}")
    return codigo_de_salida(reporte)


def main() -> None:
    sys.exit(asyncio.run(correr()))


if __name__ == "__main__":
    main()
