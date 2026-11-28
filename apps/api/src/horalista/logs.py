"""Structured JSON logs with request and conversation ids.

`request_id` travels in a context variable (set by a middleware), so every log line inside a
request carries it. The conversation id is passed explicitly with `extra={"conversation_id": ...}`
by the agent loop, because streaming responses may run in another task.
"""

import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)

# Attributes every LogRecord has; anything else came from `extra=` and is logged as a field.
_ESTANDAR = set(vars(logging.makeLogRecord({}))) | {"message", "asctime"}


class FormatoJSON(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        datos: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": request_id.get(),
            "conversation_id": None,
        }
        datos.update({k: v for k, v in vars(record).items() if k not in _ESTANDAR})
        if record.exc_info:
            datos["exc"] = self.formatException(record.exc_info)
        return json.dumps(datos, ensure_ascii=False, default=str)


def configurar_logs(nivel: str = "INFO") -> None:
    manejador = logging.StreamHandler()
    manejador.setFormatter(FormatoJSON())
    raiz = logging.getLogger()
    raiz.handlers = [manejador]
    raiz.setLevel(nivel)
