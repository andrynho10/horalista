"""Every eval scenario, played by the scripted FakeProvider, must pass: 100% or CI fails.

This proves the system around the model (tools, guardrails, domain, database), not the quality
of any model: the fake does exactly what its script says. The security scenarios script a
compromised model, so passing them means the backend blocked the attack.
"""

import os

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from horalista.conocimiento.embeddings import Embedder, EmbedderHash, EmbedderLocal
from horalista.evals.aserciones import evaluar
from horalista.evals.ejecucion import EmbedderEnCache, ejecutar_escenario
from horalista.evals.escenario import ESCENARIOS, Escenario, cargar_escenarios

ESCENARIOS_FAKE = cargar_escenarios(ESCENARIOS)


# The real model in CI. Locally, without HORALISTA_TEST_MODELO_LOCAL=1, the word-overlap
# embedder, and the retrieval checks are skipped (they are written for the real model).
MODELO_LOCAL = os.environ.get("HORALISTA_TEST_MODELO_LOCAL") == "1"
EMBEDDER: Embedder = EmbedderEnCache(EmbedderLocal() if MODELO_LOCAL else EmbedderHash())


@pytest.mark.parametrize("escenario", ESCENARIOS_FAKE, ids=lambda e: e.id)
async def test_escenario_con_fake(session: AsyncSession, escenario: Escenario) -> None:
    observacion = await ejecutar_escenario(session, escenario, proveedor=None, embedder=EMBEDDER)

    assert evaluar(escenario, observacion, recuperacion=MODELO_LOCAL) == []
