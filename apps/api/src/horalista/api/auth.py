"""Admin login: Argon2 password hashes and a signed, httpOnly session cookie.

The cookie holds only the administrator id, signed with SESSION_SECRET and time-limited. It is
httpOnly (JavaScript cannot read it, so an XSS cannot steal it) and SameSite=Lax (the browser
does not send it on cross-site POSTs, which blocks CSRF on our state-changing endpoints).

Limitation: the session is stateless, so logging out clears the cookie but a copied cookie stays
valid until it expires (SESION_HORAS). A server-side session table would allow revocation.
"""

from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request, Response, status
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.config import Settings, get_settings
from horalista.db import get_session
from horalista.models import Administrador

COOKIE = "horalista_sesion"
_hasher = PasswordHasher()  # Argon2id with the library's recommended parameters
# Verified when the user does not exist, so a wrong username takes as long as a wrong password
# (no user enumeration by timing).
_HASH_FALSO = _hasher.hash("no-es-una-contrasena-real")


def hashear(password: str) -> str:
    return _hasher.hash(password)


def verificar(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def _serializador(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.session_secret.get_secret_value(), salt="admin")


async def autenticar(session: AsyncSession, usuario: str, password: str) -> Administrador | None:
    admin = await session.scalar(select(Administrador).where(Administrador.usuario == usuario))
    if admin is None:
        verificar(_HASH_FALSO, password)
        return None
    return admin if verificar(admin.password_hash, password) else None


def abrir_sesion(respuesta: Response, admin: Administrador, settings: Settings) -> None:
    respuesta.set_cookie(
        COOKIE,
        _serializador(settings).dumps({"admin_id": admin.id}),
        max_age=settings.sesion_horas * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def cerrar_sesion(respuesta: Response, settings: Settings) -> None:
    respuesta.delete_cookie(
        COOKIE, path="/", httponly=True, secure=settings.cookie_secure, samesite="lax"
    )


async def get_admin(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Administrador:
    """The logged-in administrator, or 401. Every admin endpoint depends on this."""
    token = request.cookies.get(COOKIE)
    no_autorizado = HTTPException(status.HTTP_401_UNAUTHORIZED, "Inicia sesión para continuar.")
    if not token:
        raise no_autorizado
    try:
        datos = _serializador(settings).loads(token, max_age=settings.sesion_horas * 3600)
    except BadSignature:  # includes expired
        raise no_autorizado from None
    admin = await session.get(Administrador, int(datos["admin_id"]))
    if admin is None:
        raise no_autorizado
    return admin
