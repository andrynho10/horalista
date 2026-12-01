"""Usage limits: messages of the public demo (each one may cost tokens) and login attempts.

Counted in Postgres with one atomic upsert per use, in fixed time windows. IPs are stored only
as a keyed hash: enough to count, not enough to know who it was.
"""

import hashlib
import hmac
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Request
from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.config import Settings
from horalista.models import ContadorUso

# Header names shared with apps/web/src/proxy.ts.
HEADER_SECRETO = "x-horalista-proxy"
HEADER_IP = "x-horalista-ip"

DIA = timedelta(days=1)
HORA = timedelta(hours=1)


@dataclass(frozen=True)
class Limite:
    nombre: str
    maximo: int
    ventana: timedelta


def inicio_ventana(ahora: datetime, ventana: timedelta) -> datetime:
    """Fixed windows aligned to the epoch in UTC (a day window starts at 00:00 UTC)."""
    segundos = int(ventana.total_seconds())
    marca = int(ahora.timestamp()) // segundos * segundos
    return datetime.fromtimestamp(marca, UTC)


async def consumir(session: AsyncSession, limite: Limite, clave: str, ahora: datetime) -> bool:
    """Count one use and say whether it is still within the limit.

    One INSERT ... ON CONFLICT DO UPDATE ... RETURNING: two simultaneous requests can never
    both read the same count (no read-then-write race).
    """
    sentencia = (
        insert(ContadorUso)
        .values(
            clave=f"{limite.nombre}:{clave}",
            ventana=inicio_ventana(ahora, limite.ventana),
            cuenta=1,
        )
        .on_conflict_do_update(
            index_elements=[ContadorUso.clave, ContadorUso.ventana],
            set_={"cuenta": ContadorUso.cuenta + 1},
        )
        .returning(ContadorUso.cuenta)
    )
    cuenta = await session.scalar(sentencia)
    return cuenta is not None and cuenta <= limite.maximo


async def podar(session: AsyncSession, ahora: datetime, conservar: timedelta = 2 * DIA) -> None:
    """Drop old windows. Run at start-up (with the seed): the table stays small."""
    await session.execute(delete(ContadorUso).where(ContadorUso.ventana < ahora - conservar))


def ip_cliente(request: Request, settings: Settings) -> str:
    """The visitor's IP. Behind the web app, the API only sees the proxy's IP, so the web app
    sends the visitor's IP in a header. That header is trusted only together with the shared
    secret: anyone can send headers to a public API."""
    secreto = settings.proxy_secret
    if secreto is not None:
        recibido = request.headers.get(HEADER_SECRETO, "")
        ip = request.headers.get(HEADER_IP, "").strip()
        if ip and hmac.compare_digest(recibido.encode(), secreto.get_secret_value().encode()):
            return ip
    return request.client.host if request.client else "desconocida"


def huella(ip: str, settings: Settings) -> str:
    """Keyed hash of an IP (HMAC with the session secret): a stolen table does not reveal IPs."""
    clave = settings.session_secret.get_secret_value().encode()
    return hmac.new(clave, ip.encode(), hashlib.sha256).hexdigest()[:32]
