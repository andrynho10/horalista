"""Write the API's OpenAPI schema to a file, without starting a server.

    uv run python -m horalista.openapi ../web/openapi.json

The web app generates its TypeScript types from it (`npm run gen:api`), and CI fails if the
committed types do not match the API: a renamed field breaks the frontend build, not production.
"""

import json
import sys
from pathlib import Path

from horalista.main import app


def esquema() -> str:
    return json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main(argv: list[str]) -> None:
    destino = Path(argv[0]) if argv else Path("openapi.json")
    destino.write_bytes(esquema().encode())
    print(f"OpenAPI schema written to {destino}")


if __name__ == "__main__":
    main(sys.argv[1:])
