"""People who manage a business from the admin panel."""

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from horalista.models.base import Base, CreatedAtMixin
from horalista.models.negocio import Negocio


class Administrador(CreatedAtMixin, Base):
    """One login per business. The business comes from here, never from a request parameter:
    an administrator cannot ask for another business's data by changing a URL."""

    __tablename__ = "administrador"

    id: Mapped[int] = mapped_column(primary_key=True)
    negocio_id: Mapped[int] = mapped_column(
        ForeignKey("negocio.id", ondelete="CASCADE"), index=True
    )
    usuario: Mapped[str] = mapped_column(String(60), unique=True)
    # Argon2id hash (salt and parameters included). The password itself is never stored.
    password_hash: Mapped[str] = mapped_column(String(200))

    negocio: Mapped[Negocio] = relationship()
