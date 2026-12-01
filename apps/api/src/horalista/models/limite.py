"""Usage counters for the public demo and the login (see horalista/limites.py)."""

from datetime import datetime

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from horalista.models.base import Base


class ContadorUso(Base):
    """How many times a key (e.g. "chat_ip:<hashed ip>") was used in one time window.

    In Postgres, not in memory: the free hosting tier stops the process when idle, and more
    than one process would each keep their own count.
    """

    __tablename__ = "contador_uso"

    clave: Mapped[str] = mapped_column(String(120), primary_key=True)
    ventana: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    cuenta: Mapped[int] = mapped_column(Integer)
