# HoraLista: contexto para Claude Code

Asistente conversacional de reservas para negocios de servicios pequeños en Chile
(barberías, kinesiología). Proyecto de portafolio: **todos los datos son ficticios**.
Objetivo: demostrar, de forma verificable, agentes con tool calling, servidor MCP, evals,
guardrails, FastAPI, Next.js/TypeScript, Docker, CI/CD y despliegue real.
Prioridad: **terminado, probado y explicable** por sobre grande. Lo que no alcance va a
«trabajo futuro», nunca queda a medias.

## Estado (al 2026-12-01)

| Fase | Estado |
|---|---|
| 1. Fundaciones (monorepo, compose, modelos, Alembic, seed, CI) | ✅ |
| 2. Dominio y guardrails (disponibilidad, reservas, aprobaciones, concurrencia) | ✅ |
| 3. Herramientas + agente (registro, ejecutor, loop, proveedores, SSE) | ✅ |
| 4. RAG de FAQ (pgvector + modelo local, `responder_faq`) | ✅ |
| 5. Evals (41 escenarios YAML, runner, reportes, CI) | ✅ |
| 6. Frontend (chat + admin, auth, Docker web) | ✅ |
| 7. Servidor MCP (stdio, SDK oficial, mismo ejecutor) | ✅ |
| 8. Despliegue y pulido (límites demo, config prod, docs) | ✅ desplegado 2026-12-01 |

Repo: `github.com/andrynho10/horalista`. Demo: https://horalista-six.vercel.app (API en Render,
BD en Neon; detalle en `docs/DEPLOY.md`).
Backend: 331 tests (327 sin `HORALISTA_TEST_MODELO_LOCAL=1`), cobertura 98% (dominio 99%). Web: 12
tests (Vitest). Evals con FakeProvider: 41/41 (seguridad 7/7). Haiku (2026-12-01): 40/41 tal cual,
seguridad 7/7, US$ 0,039; el fallo era un chequeo estrecho (re-chequeo offline 41/41).

## Comandos

Desde la raíz (`make` instalado vía `winget install ezwinports.make`):
`make dev` · `make test` (pytest + cobertura dominio ≥90%) · `make lint` (ruff + mypy) ·
`make format` · `make migrate` · `make seed` · `make evals` (FakeProvider; modelo real:
`make evals ARGS="--proveedor anthropic --modelo claude-haiku-5-5"`, cuesta dinero).

Desde `apps/api`: `uv run pytest`, `uv run alembic upgrade head`, `uv run alembic check`.
Los comandos `make` van en la raíz; los `uv run alembic ...` en `apps/api`.

Desde `apps/web`: `npm run dev` (puerto 3000, reenvía `/api/*` a :8000) · `npm test` ·
`npm run lint` · `npm run typecheck` · `npm run build`. Servidor MCP (en `apps/api`):
`uv run horalista-mcp --negocio barberia-don-pepe` (stdio; config de Claude Desktop en el README). Tipos de la API: en `apps/api`
`uv run python -m horalista.openapi ../web/openapi.json`, luego en `apps/web` `npm run gen:api`
(CI falla si quedan desactualizados). `docker compose up --build` levanta db + api + web.
En PowerShell, tras instalar Node, refrescar PATH:
`$env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User")`.

Windows: Docker Desktop debe estar abierto. Si no arranca por un socket bloqueado en
`%LOCALAPPDATA%\docker-secrets-engine`, ver el historial (se resolvió renombrando la carpeta).

## Estructura

```
apps/api/src/horalista/
  config.py (+ url_asyncpg para Neon), db.py, main.py, logs.py
  limites.py     contadores de la demo (upsert en contador_uso), IP del visitante vía proxy
  metricas.py    métricas del panel en SQL (percentile_cont); openapi.py exporta el esquema
  models/        ORM (negocio, agenda, conversacion, conocimiento, administrador, base con enums)
  dominio/       reglas de negocio puras: catalogo, disponibilidad, reservas, aprobaciones,
                 telefono, tiempo, errores. No sabe nada de HTTP ni de IA.
  herramientas/  base (Herramienta, Contexto, Riesgo), catalogo (9 tools), ejecutor (guardrails)
  agente/        tipos neutrales, prompt, loop, costos, proveedores/{fake,claude,openai_compatible,fabrica}
  conocimiento/  RAG: fragmentar (Markdown por `## `), embeddings (Local/Hash), ingesta, busqueda
  api/           deps, conversaciones (chat + SSE), auth (Argon2 + cookie firmada), admin (/admin/*)
  servidor_mcp/  servidor (Server de bajo nivel: tools/list + tools/call sobre el mismo ejecutor),
                 __main__ (CLI `horalista-mcp`, stdio, logs a stderr)
  seed/          datos ficticios: Barbería Don Pepe (Providencia), Kine Andes (Ñuñoa);
                 seed/conocimiento/<slug>/{politicas,faq}.md
apps/api/migrations/versions/  0001 inicial, 0002 email cliente, 0003 turnos,
                 0004 pgvector + embedding en fragmento, 0005 administradores,
                 0006 contador_uso
  evals/         escenario (formato YAML + placeholders), ejecucion (corre un escenario, reloj fijo),
                 aserciones (chequeos + 4 invariantes), reporte (JSON/Markdown), juez, __main__ (CLI)
apps/api/evals/escenarios/  41 escenarios en 7 archivos YAML · evals/reports/ (git-ignored)
apps/api/tests/  dominio/, herramientas/, agente/, api/, conocimiento/, evals/, servidor_mcp/
                 (+ tests/dominio/factories.py)
apps/web/         Next.js 16: src/app/{page, chat/[negocio], admin/login, admin/(panel)/{page,agenda,
                 conversaciones,conversaciones/[id],acciones}}, src/components/{chat,estado},
                 src/lib/{api (openapi-fetch), api-schema.ts (generado), sse, formato} + tests,
                 openapi.json (generado y commiteado), Dockerfile (standalone)
docs/adr/        0001 guardrails en backend · 0002 agente sin framework · 0003 FakeProvider ·
                 0004 human-in-the-loop · 0005 SSE vs WebSockets · 0006 pgvector en Postgres ·
                 0007 embeddings locales · 0008 evals por resultados · 0009 auth admin + proxy · 0010 servidor MCP
docs/DEPLOY.md (pasos y variables, lista manual, primer deploy) · ARCHITECTURE.md (Mermaid)
render.yaml      Blueprint de la API (Render, plan free, autoDeployTrigger: checksPass)
apps/api/scripts/start.sh  migra, re-siembra y sirve (Compose y Render); imagen corre como `app`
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
  `archivo.md > Sección`, que queda en la salida de la herramienta y en la traza del panel; **el
  cliente nunca ve nombres de archivo**, responde en lenguaje natural). Embeddings locales `paraphrase-multilingual-MiniLM-L12-v2` (384 dim,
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
  «no pasó nada». 4 invariantes: turno normal, sin `error_interno`, no prometer sin herramienta
  (regex `_PROMESA`), no mostrar archivos internos (`_ARCHIVO_INTERNO`, `*.md`). En seguridad el guion fake hace de **modelo comprometido**: se usa
  `herramientas_no_ejecutadas` + estado de BD. Con embedder hash se omiten los chequeos de
  recuperación. Salida 1 si falla algo con fake o cualquier escenario de seguridad.
- **Web (ADR 0009):** Next.js **16** (el enunciado decía 15; 16 es la versión vigente y 15 solo
  recibe backports). El navegador solo habla con Next, que reenvía `/api/*` a FastAPI
  (`rewrites`, se resuelven **al compilar**: `API_URL` es build arg). Cookie de sesión firmada
  con itsdangerous (`SESSION_SECRET`), httpOnly, SameSite=Lax, Secure en producción; la API no
  arranca en producción con el secreto por defecto o sin cookie segura. Argon2id con hash falso
  si el usuario no existe (sin enumeración por tiempo). Todo `/admin` usa `admin.negocio_id`;
  lo de otro negocio da 404. Sin CSRF token (SameSite + solo POST cambian estado). Login limitado a
  10 intentos por IP por hora. Métricas sin datos → `null` («—», «desconocido»), nunca 0.
- **MCP (ADR 0010):** para el **personal del negocio**, no para clientes. Un proceso por negocio
  (`--negocio` o `MCP_NEGOCIO`, validado al arrancar). Mismos esquemas y mismo
  `ejecutar_herramienta` (registro filtrado: sin `escalar_a_humano`, ver `SOLO_CHAT`).
  `origen=MCP`, `solo_propuestas_sensibles=True`: cancelar/reprogramar hacen **ensayo** (id o
  teléfono malos se rechazan) y luego quedan como `AccionPropuesta` sin conversación. Sin
  conversación, `confirmado=false` = ensayo con resumen, `true` = ejecuta (no hay turno
  posterior; el cliente MCP pide permiso). Errores = resultado con `isError`, no error de
  protocolo. Una transacción por llamada. Anotaciones `readOnlyHint`/`destructiveHint` son solo
  pistas. No se guarda en `tool_call` (solo log `mcp_tool_call`).
- **Demo pública (Fase 8):** límites en Postgres (`contador_uso`, upsert atómico, ventanas fijas
  UTC): mensajes por IP/día, total/día, conversaciones por IP/día, login por IP/hora. Vacíos =
  sin límite (desarrollo). La IP llega en `x-horalista-ip` desde `proxy.ts` y solo se cree con
  `x-horalista-proxy` = `PROXY_SECRET`; si no, se usa la dirección que ve la API. IP guardada
  como HMAC. Producción con modelo real exige `DEMO_MENSAJES_TOTAL_DIA`. Despliegue: Neon
  (directo, sin pooler: asyncpg + PgBouncer transaccional rompe prepared statements) + Render
  free (`EMBEDDINGS_PROVIDER=none`, re-siembra en cada arranque) + Vercel (root `apps/web`,
  `API_URL` al compilar).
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
- `Settings` usa `env_ignore_empty=True`: un `SESSION_SECRET=` vacío firmaría cookies con clave
  vacía (y producción lo aceptaría). Test en `test_admin.py`.
- SSE detrás de Next: sin `Cache-Control: no-transform`, Next comprime con gzip y entrega todos
  los eventos al final. Solo se ve con un modelo real (con fake el turno dura ms). Test en
  `test_chat.py`. En el chat, la etiqueta de herramienta no se reemplaza en `pensando`.
- Rebuild de la API re-corre el seed y borra conversaciones: el chat muestra «ya no existe»
  (404 → `ErrorHttp`) en vez de «revisa tu conexión».
- Re-seed recrea los administradores: una cookie vieja apunta a un id inexistente → 401 (correcto).
- ESLint de React 19 (`react-hooks/set-state-in-effect`): no llamar una función que hace setState
  dentro de `useEffect`; usar `.then(...)` en el efecto y un contador `version` para recargar.
- `apps/web/public` vacío no existe en un clon (git no guarda carpetas vacías): no copiarlo en
  el Dockerfile.
- Alembic dentro de un loop async: correrlo con `asyncio.to_thread` (su env.py usa `asyncio.run`).
- MCP stdio: stdout es el protocolo. Nada de `print`; los logs van a stderr (`StreamHandler`).
- El `Client` de MCP (anyio) no puede vivir en un fixture de pytest-asyncio (setup y teardown en
  tareas distintas → «exit cancel scope in a different task»): usar `async with` en el test.
- `StdioServerParameters` pasa un entorno mínimo al subproceso: reenviar las `COVERAGE_*` para que
  `patch = ["subprocess"]` (pyproject) mida el proceso.
- El primer `responder_faq` por MCP tarda ~6 s (carga el modelo local); después, milisegundos.
- El modelo local se guarda en `directorio_modelos()` (`%LOCALAPPDATA%\horalista\models`), no en
  `%TEMP%`: Windows limpia la temporal y el primer FAQ por MCP volvía a bajar ~200 MB (visto en
  Claude Desktop, minutos de espera). `FASTEMBED_CACHE_PATH` sigue ganando (Docker, CI).
- La caché del modelo horneada en la imagen la crea root: `chmod -R a+rX /opt/models` o el
  usuario `app` ve «Permission denied» en la caché de HF.
- `npx prettier` no es dependencia de `apps/web`: npx lo descarga y reformatea a 80 columnas.
  No usarlo; el estilo lo fija ESLint.
- Render despliega dos veces el primer commit (Blueprint + `checksPass` al terminar el CI): un
  request justo en el cambio de instancia puede dar 502 en Vercel. No es un bug.
- Llamadas directas a Render (sin Vercel) se cuentan por la IP interna de su proxy, que rota
  entre varias: el límite por visitante no las ata bien; el tope total diario sí.
- Next 16: `proxy.ts` (antes middleware) puede agregar headers a la petición y llegan a los
  destinos de `rewrites` (`NextResponse.next({ request: { headers } })`).

## Definición de terminado (del enunciado)

`docker compose up` desde un clon limpio en <5 min con datos demo; CI verde; cobertura dominio
≥90%; 100% evals con Fake; seguridad en verde con modelo real; ninguna acción sobre la agenda sin
pasar por el dominio; sin secretos en git; `.env.example` completo.

Notas personales de trabajo (protocolo, pendientes): `CLAUDE.local.md` (git-ignored, lo lee
Claude Code igual). Responder siempre en **español**.
