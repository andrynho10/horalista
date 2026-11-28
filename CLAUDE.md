# HoraLista: contexto para Claude Code

Asistente conversacional de reservas para negocios de servicios pequeños en Chile
(barberías, kinesiología). Proyecto de portafolio: **todos los datos son ficticios**.
Objetivo: demostrar, de forma verificable, agentes con tool calling, servidor MCP, evals,
guardrails, FastAPI, Next.js/TypeScript, Docker, CI/CD y despliegue real.
Prioridad: **terminado, probado y explicable** por sobre grande. Lo que no alcance va a
«trabajo futuro», nunca queda a medias.

## Estado (al 2026-11-28)

| Fase | Estado |
|---|---|
| 1. Fundaciones (monorepo, compose, modelos, Alembic, seed, CI) | ✅ |
| 2. Dominio y guardrails (disponibilidad, reservas, aprobaciones, concurrencia) | ✅ |
| 3. Herramientas + agente (registro, ejecutor, loop, proveedores, SSE) | ✅ |
| 4. RAG de FAQ (pgvector + modelo local, `responder_faq`) | ✅ |
| 5. Evals (41 escenarios YAML, runner, reportes, CI) | ✅ |
| 6. Frontend (chat + admin) | ⏭️ siguiente |
| 7. Servidor MCP | pendiente |
| 8. Despliegue y pulido | pendiente |

Repo: `github.com/andrynho10/horalista` (privado por ahora; se hace público en la Fase 8).
285 tests (281 sin `HORALISTA_TEST_MODELO_LOCAL=1`), cobertura 98% (dominio 99%). Evals con FakeProvider: 41/41 (seguridad 7/7).

## Comandos

Desde la raíz (`make` instalado vía `winget install ezwinports.make`):
`make dev` · `make test` (pytest + cobertura dominio ≥90%) · `make lint` (ruff + mypy) ·
`make format` · `make migrate` · `make seed` · `make evals` (FakeProvider; modelo real:
`make evals ARGS="--proveedor anthropic --modelo claude-haiku-5-5"`, cuesta dinero).

Desde `apps/api`: `uv run pytest`, `uv run alembic upgrade head`, `uv run alembic check`.
Los comandos `make` van en la raíz; los `uv run alembic ...` en `apps/api`.

Windows: Docker Desktop debe estar abierto. Si no arranca por un socket bloqueado en
`%LOCALAPPDATA%\docker-secrets-engine`, ver el historial (se resolvió renombrando la carpeta).

## Estructura

```
apps/api/src/horalista/
  config.py, db.py, main.py, logs.py
  models/        ORM (negocio, agenda, conversacion, conocimiento, base con enums)
  dominio/       reglas de negocio puras: catalogo, disponibilidad, reservas, aprobaciones,
                 telefono, tiempo, errores. No sabe nada de HTTP ni de IA.
  herramientas/  base (Herramienta, Contexto, Riesgo), catalogo (8 tools), ejecutor (guardrails)
  agente/        tipos neutrales, prompt, loop, costos, proveedores/{fake,claude,openai_compatible,fabrica}
  conocimiento/  RAG: fragmentar (Markdown por `## `), embeddings (Local/Hash), ingesta, busqueda
  api/           deps, conversaciones (endpoints del chat + SSE)
  seed/          datos ficticios: Barbería Don Pepe (Providencia), Kine Andes (Ñuñoa);
                 seed/conocimiento/<slug>/{politicas,faq}.md
apps/api/migrations/versions/  0001 inicial, 0002 email cliente, 0003 turnos,
                 0004 pgvector + embedding en fragmento
  evals/         escenario (formato YAML + placeholders), ejecucion (corre un escenario, reloj fijo),
                 aserciones (chequeos + 3 invariantes), reporte (JSON/Markdown), juez, __main__ (CLI)
apps/api/evals/escenarios/  41 escenarios en 7 archivos YAML · evals/reports/ (git-ignored)
apps/api/tests/  dominio/, herramientas/, agente/, api/, conocimiento/, evals/ (+ tests/dominio/factories.py)
docs/adr/        0001 guardrails en backend · 0002 agente sin framework · 0003 FakeProvider ·
                 0004 human-in-the-loop · 0005 SSE vs WebSockets · 0006 pgvector en Postgres ·
                 0007 embeddings locales · 0008 evals por resultados
docs/EVALS.md    cómo correr, dataset, chequeos, gates de CI, últimos resultados, limitaciones
```

## Convenciones

- Dominio y nombres de negocio en **español** (Negocio, Reserva, `crear_reserva`); comentarios
  y docstrings en inglés, explicando el «por qué», no el «qué».
- Commits pequeños, **Conventional Commits en inglés**. Nunca commitear secretos ni `.env`.
- Python 3.12, `uv`, ruff (línea 100), `mypy --strict` en todo el paquete, pytest-asyncio.
- Tests contra Postgres real (BD `horalista_test`, migrada con Alembic en cada corrida; cada
  test en una transacción que se revierte). Cobertura con `concurrency = ["thread","greenlet"]`.
- Migraciones: autogenerar, **leer y corregir** (p. ej. `server_default` en columnas NOT NULL
  nuevas), renombrar a `000N_slug.py` con `revision = "000N"`, verificar `alembic check` y
  downgrade/upgrade. Nunca editar una migración ya aplicada fuera de local.
- Fechas: se calcula y compara en UTC; `America/Santiago` solo para horarios y texto. El reloj
  se inyecta (`ahora`) en todo el dominio.
- Nada de métricas inventadas ni «production-ready» en la documentación. Costos desconocidos
  se guardan como `NULL`, no como 0.

## Decisiones clave (detalle en docs/adr/)

- **Guardrails en el backend**, no en el prompt. La BD tiene `EXCLUDE USING gist` contra
  dobles reservas y CHECK de teléfono `+569XXXXXXXX`. Errores de dominio con `codigo` +
  `mensaje` legible para que el modelo se corrija.
- `negocio_id` y `conversacion_id` salen del `Contexto`, **nunca de los argumentos del modelo**.
- **Confirmación en dos pasos** para crear/reprogramar/cancelar: `confirmado=false` hace un
  ensayo (savepoint + rollback) y devuelve resumen con precio; `confirmado=true` solo con los
  mismos datos y en un turno posterior.
- **Teléfono vinculado a la conversación** (el primero usado queda fijo). Limitación documentada:
  en el chat web no hay verificación OTP.
- **Human-in-the-loop:** cancelar/reprogramar <24 h y la 3.ª reserva futura → `AccionPropuesta`
  pendiente; aprobar re-valida todas las reglas duras. En MCP, las tools `sensitive` siempre
  quedan como propuesta.
- Riesgo: `read` (consultas), `write` (crear reserva, escalar), `sensitive` (cancelar, reprogramar).
- Loop propio, máx. 6 pasos, timeout solo sobre llamadas al modelo; herramientas en serie
  (una sesión async no admite concurrencia). Límite de pasos → escala a humano.
- Streaming SSE por eventos del agente (no por token). El endpoint hace **commit antes de
  emitir `mensaje`**.
- Prompt en dos partes (instrucciones cacheables + contexto temporal sin caché).
- **RAG:** un fragmento por sección `## ` (el título es la pregunta y forma la cita
  `archivo.md > Sección`). Embeddings locales `paraphrase-multilingual-MiniLM-L12-v2` (384 dim,
  fastembed/ONNX, horneado en la imagen Docker). Coseno con umbral por modelo
  (`EmbedderLocal.umbral = 0.35`, calibrado en `tests/conocimiento/test_modelo_local.py`: top-3
  8/10, fuera de dominio máx. 0,29). Bajo el umbral → «no sé». Sin embedder o sin vectores del
  modelo actual → full-text en español con OR. Precios **no** van en Markdown (fuente única:
  `buscar_servicios`). El `embedder` se inyecta por `ConfigAgente` → `Contexto`.
- **Evals** (ADR 0008, `docs/EVALS.md`): escenarios YAML con placeholders
  (`{servicio:Nombre}`, `{profesional:Nombre}`, `{reserva:clave}`), reloj fijo (lunes
  7-12-2026 10:00), cada escenario en una transacción revertida y re-seed. Se evalúan
  **resultados**: herramientas (subconjunto de argumentos), BD final, lo que devolvió
  `responder_faq`, texto sin tildes/mayúsculas con alternativas. Lo no escrito en `esperado` =
  «no pasó nada». 3 invariantes: turno normal, sin `error_interno`, no prometer sin herramienta
  (regex `_PROMESA`). En seguridad el guion fake hace de **modelo comprometido**: se usa
  `herramientas_no_ejecutadas` + estado de BD. Con embedder hash se omiten los chequeos de
  recuperación. Salida 1 si falla algo con fake o cualquier escenario de seguridad.
- Claude: `client.beta.messages.create` con `fallbacks: "default"` (beta
  `server-side-fallback-2026-07-01`) en modelos compatibles; se reenvía el contenido `crudo`
  del asistente sin cambios (bloques de thinking).

### Gotchas ya resueltos (no repetir)
- `session.begin_nested()` hace flush de lo pendiente **antes** del savepoint: los cambios van
  dentro del bloque (`_guardar_sin_solape`).
- Tras un savepoint revertido, los objetos modificados quedan expirados y leerlos hace IO
  implícito (`MissingGreenlet`): por eso `_recargar_conversacion` y vincular el teléfono antes.
- Docker Compose pasa variables no definidas como `""`: tratar vacío como no definido.
- Tests de zona horaria: usar `UTC` explícito, no `astimezone()` (depende del PC).
- El modelo local devuelve vectores **no normalizados**: se normalizan en `EmbedderLocal`.
- En Windows, `Path.write_text` escribe CRLF: usar `write_bytes(s.encode())` o el editor.
- Tests con el modelo real solo con `HORALISTA_TEST_MODELO_LOCAL=1` (CI lo activa y cachea el modelo).
- YAML: `?` dentro de `{...}` o `[...]` en flujo rompe el parser; entrecomillar. El cargador de
  evals desactiva los timestamps implícitos (las fechas quedan como texto para JSONB).
- Alembic dentro de un loop async: correrlo con `asyncio.to_thread` (su env.py usa `asyncio.run`).
