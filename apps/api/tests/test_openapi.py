import json
from pathlib import Path

from horalista.openapi import main


def test_escribe_el_esquema_con_las_rutas_admin(tmp_path: Path) -> None:
    destino = tmp_path / "openapi.json"

    main([str(destino)])

    rutas = json.loads(destino.read_text(encoding="utf-8"))["paths"]
    assert "/admin/acciones/{accion_id}/aprobar" in rutas
    assert "/conversaciones/{conversacion_id}/mensajes" in rutas
