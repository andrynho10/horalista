# Architecture

## Components

```mermaid
flowchart LR
    subgraph Navegador
        C[Cliente: /chat/negocio]
        A[Negocio: /admin]
    end
    subgraph Web["apps/web (Next.js 16)"]
        P[proxy.ts<br/>IP del visitante + secreto]
        R["rewrites /api/* → API"]
    end
    subgraph API["apps/api (FastAPI)"]
        CH[api/conversaciones<br/>chat + SSE + límites]
        AD[api/admin<br/>cookie firmada, Argon2]
        LO[agente/loop<br/>máx. 6 pasos]
        PR[agente/proveedores<br/>Claude · OpenAI · Ollama · fake]
        EJ[herramientas/ejecutor<br/>la única puerta a la BD]
        DO[dominio<br/>reglas de negocio puras]
        RAG[conocimiento<br/>fragmentos + embeddings]
    end
    MCP[servidor_mcp<br/>stdio] --> EJ
    CD[Claude Desktop] -->|JSON-RPC por stdio| MCP
    LLM[(API del modelo)]
    DB[(Postgres 16 + pgvector)]

    C --> P --> R --> CH
    A --> P
    R --> AD
    CH --> LO --> PR --> LLM
    LO --> EJ --> DO --> DB
    EJ --> RAG --> DB
    AD --> DO
```

Layers, from the outside in:

- **Web.** It never holds business rules. It renders, streams, and forwards `/api/*`
  ([ADR 0009](adr/0009-auth-admin-cookie-y-proxy.md)).
- **API routes.** HTTP only: validation of the request body, auth, limits, status codes.
- **Agent** (`agente/`). It talks to the model and runs tool calls in series. It knows
  providers, not rules ([ADR 0002](adr/0002-agente-sin-framework.md)).
- **Executor** (`herramientas/ejecutor.py`). It is the only path from a model, the chat or MCP,
  to the database:
  - schema validation with unknown fields rejected;
  - the phone bound to the conversation;
  - two-step confirmation;
  - proposals for sensitive actions;
  - a savepoint per call.
- **Domain** (`dominio/`). The rules: availability, bookings, the 24-hour rule, approvals. It
  takes `ahora` as a parameter and knows nothing of HTTP or AI. The database adds the last
  line:
  - `EXCLUDE USING gist` against overlapping bookings;
  - a `CHECK` on the phone format.

## One chat turn

```mermaid
sequenceDiagram
    autonumber
    actor U as Cliente
    participant W as Next.js
    participant API as FastAPI
    participant L as Loop del agente
    participant M as Modelo
    participant E as Ejecutor
    participant D as Dominio + Postgres

    U->>W: POST /api/conversaciones/{id}/mensajes
    W->>API: mismo request + IP del visitante + secreto
    API->>D: límites (upsert en contador_uso)
    alt sobre el límite
        API-->>U: 429 con mensaje legible
    end
    API-->>U: 200 text/event-stream
    API->>L: ejecutar_turno
    L->>D: SELECT ... FOR UPDATE (la conversación: un turno a la vez)
    L-->>U: event: turno_inicio
    loop hasta 6 pasos
        L-->>U: event: pensando
        L->>M: historial + prompt + herramientas
        M-->>L: texto, o llamadas a herramientas
        opt llamadas a herramientas (en serie)
            L-->>U: event: herramienta_inicio
            L->>E: nombre + argumentos del modelo
            E->>E: esquema, teléfono, confirmación
            E->>D: dentro de un savepoint
            D-->>E: resultado, o error con código + mensaje
            E-->>L: resultado (el modelo lo lee y se corrige)
            L-->>U: event: herramienta_fin
        end
    end
    L->>D: guarda turno, mensajes, tool calls, costo
    API->>D: COMMIT
    API-->>U: event: mensaje (solo después del commit)
    API-->>U: event: fin
```

Why the order matters:

- **The commit comes before `mensaje`.** The customer is never told about a booking that was not
  saved. If the browser disconnects before the commit, the whole turn rolls back.
- **The conversation is locked** (`FOR UPDATE`). Two messages sent at once from two tabs are
  processed one after the other, not interleaved.
- **A two-step action spans two turns.** `confirmado=false` runs the action inside a savepoint
  and rolls it back. That is a dry run that validates everything and returns a summary. The
  pending confirmation is stored with the turn number. `confirmado=true` is only accepted with
  the same arguments, in a later turn, which means after the customer wrote something.

## Data model (main tables)

```mermaid
erDiagram
    negocio ||--o{ servicio : ofrece
    negocio ||--o{ profesional : emplea
    profesional }o--o{ servicio : realiza
    profesional ||--o{ horario : trabaja
    negocio ||--o{ reserva : tiene
    cliente ||--o{ reserva : hace
    negocio ||--o{ conversacion : recibe
    conversacion ||--o{ mensaje : contiene
    conversacion ||--o{ turno_agente : "se procesa en"
    turno_agente ||--o{ tool_call : registra
    negocio ||--o{ accion_propuesta : "por aprobar"
    negocio ||--o{ documento : publica
    documento ||--o{ fragmento : "se divide en"
    negocio ||--o{ administrador : "se gestiona con"
```

`contador_uso` (demo limits) stands alone. Its key is `clave` plus `ventana`, and the IPs in it
are keyed hashes.

## Deployment

```mermaid
flowchart LR
    B[Navegador] --> V["Vercel: apps/web"]
    V -->|"/api/* + PROXY_SECRET"| R["Render: imagen de apps/api"]
    R --> N[("Neon: Postgres + pgvector")]
    R --> AN[(Anthropic API)]
    GH[GitHub Actions CI] -.->|checks pass| R
    GH -.-> V
```

Steps and variables: [DEPLOY.md](DEPLOY.md).
