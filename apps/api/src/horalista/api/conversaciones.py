"""Public chat API: business info, conversations and messages (the reply streams as SSE)."""

import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from horalista.agente.loop import ConfigAgente, ejecutar_turno
from horalista.agente.proveedores.base import LLMProvider
from horalista.api.deps import (
    FabricaSesiones,
    Reloj,
    get_config_agente,
    get_fabrica_sesiones,
    get_proveedor,
    get_reloj,
)
from horalista.config import Settings, get_settings
from horalista.dominio.catalogo import obtener_negocio_por_slug
from horalista.dominio.errores import ErrorDominio
from horalista.limites import DIA, Limite, consumir, huella, ip_cliente
from horalista.models import Canal, Conversacion, Mensaje, Negocio

logger = logging.getLogger(__name__)
router = APIRouter(tags=["chat"])

Fabrica = Annotated[FabricaSesiones, Depends(get_fabrica_sesiones)]
SettingsDep = Annotated[Settings, Depends(get_settings)]

LIMITE_ALCANZADO = (
    "La demo pública llegó a su límite de mensajes por hoy. Vuelve mañana, o corre el proyecto "
    "en tu computador (instrucciones en el README)."
)


class NegocioPublico(BaseModel):
    slug: str
    nombre: str
    rubro: str
    direccion: str
    comuna: str


class ConversacionCreada(BaseModel):
    id: UUID


class MensajeOut(BaseModel):
    rol: str
    texto: str
    creado: datetime


class MensajeIn(BaseModel):
    texto: str = Field(min_length=1, max_length=1000)


async def _negocio(fabrica: FabricaSesiones, slug: str) -> Negocio:
    async with fabrica() as session:
        try:
            return await obtener_negocio_por_slug(session, slug)
        except ErrorDominio as error:
            raise HTTPException(status.HTTP_404_NOT_FOUND, error.mensaje) from error


@router.get("/negocios/{slug}", response_model=NegocioPublico)
async def ver_negocio(slug: str, fabrica: Fabrica) -> Negocio:
    return await _negocio(fabrica, slug)


@router.post(
    "/negocios/{slug}/conversaciones",
    response_model=ConversacionCreada,
    status_code=status.HTTP_201_CREATED,
)
async def crear_conversacion(
    slug: str,
    request: Request,
    fabrica: Fabrica,
    settings: SettingsDep,
    reloj: Annotated[Reloj, Depends(get_reloj)],
) -> ConversacionCreada:
    negocio = await _negocio(fabrica, slug)
    await _limitar(
        fabrica,
        request,
        settings,
        reloj(),
        [("conversaciones_ip", settings.demo_conversaciones_ip_dia, True)],
    )
    async with fabrica() as session:
        conversacion = Conversacion(negocio_id=negocio.id, canal=Canal.WEB)
        session.add(conversacion)
        await session.commit()
        return ConversacionCreada(id=conversacion.id)


@router.get("/conversaciones/{conversacion_id}/mensajes", response_model=list[MensajeOut])
async def listar_mensajes(conversacion_id: UUID, fabrica: Fabrica) -> list[MensajeOut]:
    async with fabrica() as session:
        await _exigir_conversacion(session, conversacion_id)
        mensajes = await session.scalars(
            select(Mensaje).where(Mensaje.conversacion_id == conversacion_id).order_by(Mensaje.id)
        )
        return [
            MensajeOut(rol=m.rol.value, texto=m.contenido, creado=m.created_at) for m in mensajes
        ]


@router.post(
    "/conversaciones/{conversacion_id}/mensajes",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def enviar_mensaje(
    conversacion_id: UUID,
    mensaje: MensajeIn,
    fabrica: Fabrica,
    proveedor: Annotated[LLMProvider, Depends(get_proveedor)],
    reloj: Annotated[Reloj, Depends(get_reloj)],
    config: Annotated[ConfigAgente, Depends(get_config_agente)],
    request: Request,
    settings: SettingsDep,
) -> StreamingResponse:
    """Run one agent turn and stream its progress as Server-Sent Events.

    Events: turno_inicio, pensando, herramienta_inicio, herramienta_fin, mensaje, fin
    (or error).
    """
    async with fabrica() as session:
        await _exigir_conversacion(session, conversacion_id)
    # Before the stream starts: a 429 is a normal HTTP answer the web app can show.
    await _limitar(
        fabrica,
        request,
        settings,
        reloj(),
        [
            ("mensajes_ip", settings.demo_mensajes_ip_dia, True),
            ("mensajes_total", settings.demo_mensajes_total_dia, False),
        ],
    )

    async def eventos() -> AsyncIterator[str]:
        async with fabrica() as session:
            try:
                turno = ejecutar_turno(
                    session,
                    proveedor,
                    conversacion_id=conversacion_id,
                    texto=mensaje.texto,
                    ahora=reloj(),
                    config=config,
                )
                async for evento in turno:
                    if evento.tipo == "mensaje":
                        # Commit BEFORE telling the customer anything: never announce a booking
                        # that was not saved.
                        await session.commit()
                    yield formato_sse(evento.tipo, evento.datos)
            except Exception:
                logger.exception("turn_failed", extra={"conversation_id": str(conversacion_id)})
                await session.rollback()
                yield formato_sse("error", {"mensaje": "Ocurrió un error inesperado."})

    return StreamingResponse(
        eventos(),
        media_type="text/event-stream",
        # no-transform: proxies must not compress the stream. Next.js gzips proxied responses
        # and, to do so, held every event until the turn ended (found with a real model).
        # X-Accel-Buffering: the same for nginx.
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


async def _limitar(
    fabrica: FabricaSesiones,
    request: Request,
    settings: Settings,
    ahora: datetime,
    limites: list[tuple[str, int | None, bool]],
) -> None:
    """Count this request against each (name, daily maximum, per visitor?) limit, in order.

    Stops at the first exceeded one, so a visitor over their own limit does not use up the
    shared daily total. The counts are committed at once, even when the request is refused.
    """
    visitante = huella(ip_cliente(request, settings), settings)
    async with fabrica() as session:
        for nombre, maximo, por_visitante in limites:
            if maximo is None:
                continue
            clave = visitante if por_visitante else "todos"
            if not await consumir(session, Limite(nombre, maximo, DIA), clave, ahora):
                await session.commit()
                raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, LIMITE_ALCANZADO)
        await session.commit()


def formato_sse(evento: str, datos: dict[str, Any]) -> str:
    """One SSE frame: an `event:` line, a `data:` line with JSON, and a blank line."""
    return f"event: {evento}\ndata: {json.dumps(datos, ensure_ascii=False)}\n\n"


async def _exigir_conversacion(session: Any, conversacion_id: UUID) -> None:
    if await session.get(Conversacion, conversacion_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "La conversación no existe.")
