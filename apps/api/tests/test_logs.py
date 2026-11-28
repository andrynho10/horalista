import json
import logging
import sys

from horalista import logs


def test_log_lines_are_json_with_request_id_and_extra_fields() -> None:
    token = logs.request_id.set("req-1")
    try:
        registro = logging.makeLogRecord(
            {"name": "x", "levelname": "INFO", "msg": "turn_finished", "turno": 3}
        )
        linea = json.loads(logs.FormatoJSON().format(registro))
    finally:
        logs.request_id.reset(token)

    assert linea["msg"] == "turn_finished"
    assert linea["request_id"] == "req-1"
    assert linea["turno"] == 3


def test_exceptions_are_included() -> None:
    try:
        raise ValueError("boom")
    except ValueError:
        registro = logging.LogRecord("x", logging.ERROR, __file__, 1, "fallo", None, None)
        registro.exc_info = sys.exc_info()

    assert "ValueError: boom" in json.loads(logs.FormatoJSON().format(registro))["exc"]


def test_configure_installs_a_single_json_handler() -> None:
    raiz = logging.getLogger()
    anteriores, nivel = raiz.handlers[:], raiz.level
    try:
        logs.configurar_logs("WARNING")
        assert len(raiz.handlers) == 1
        assert isinstance(raiz.handlers[0].formatter, logs.FormatoJSON)
        assert raiz.level == logging.WARNING
    finally:
        raiz.handlers, raiz.level = anteriores, nivel
