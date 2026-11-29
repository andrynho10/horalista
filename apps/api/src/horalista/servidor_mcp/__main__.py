"""Entry point: `python -m horalista.servidor_mcp --negocio barberia-don-pepe` (or `horalista-mcp`).

stdout carries the protocol (JSON-RPC), so nothing else may print there: logs go to stderr.
"""

import argparse
import asyncio
import logging
import sys

from mcp.server.stdio import stdio_server

from horalista.config import get_settings
from horalista.conocimiento.embeddings import crear_embedder
from horalista.db import SessionFactory, engine
from horalista.dominio.errores import ErrorDominio
from horalista.dominio.tiempo import ahora
from horalista.logs import configurar_logs
from horalista.servidor_mcp.servidor import ConfigMCP, crear_servidor

logger = logging.getLogger("horalista.servidor_mcp")


async def servir(config: ConfigMCP) -> int:
    try:
        try:
            servidor = await crear_servidor(config)
        except ErrorDominio as error:
            logger.error("mcp_start_failed", extra={"motivo": error.mensaje})
            return 2
        logger.info("mcp_ready", extra={"negocio": config.negocio_slug})
        async with stdio_server() as (lectura, escritura):
            await servidor.run(lectura, escritura, servidor.create_initialization_options())
        return 0
    finally:
        # Close the pooled connections inside this event loop, before asyncio.run closes it.
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        prog="horalista-mcp", description="Servidor MCP (stdio) de HoraLista para un negocio."
    )
    parser.add_argument(
        "--negocio",
        default=settings.mcp_negocio,
        help="slug del negocio, ej. barberia-don-pepe (por defecto: MCP_NEGOCIO)",
    )
    argumentos = parser.parse_args(argv)
    if not argumentos.negocio:
        parser.error("indica el negocio con --negocio o la variable MCP_NEGOCIO")
    configurar_logs(settings.log_level)  # StreamHandler writes to stderr
    config = ConfigMCP(
        negocio_slug=argumentos.negocio,
        fabrica=SessionFactory,
        reloj=ahora,
        embedder=crear_embedder(settings),  # the local model loads lazily, on the first FAQ
    )
    return asyncio.run(servir(config))


if __name__ == "__main__":
    sys.exit(main())
