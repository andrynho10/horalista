# Deploying HoraLista

Three free services, each configured only through environment variables:

| Part | Service | Free plan limits that matter here |
|---|---|---|
| Database | [Neon](https://neon.tech) (Postgres 16 + pgvector) | 0.5 GB storage, compute pauses when idle |
| API (FastAPI, Docker) | [Render](https://render.com) web service | 512 MB RAM, sleeps after 15 min idle (first request then takes about a minute) |
| Web (Next.js) | [Vercel](https://vercel.com) | Hobby plan, non-commercial use |

```
browser ──► Vercel (Next.js) ──/api/*──► Render (FastAPI) ──► Neon (Postgres)
              proxy.ts adds the visitor's IP          │
              and PROXY_SECRET                        └──► Anthropic API (the model)
```

The browser only talks to Vercel. Vercel forwards `/api/*` to the API ([ADR 0009](adr/0009-auth-admin-cookie-y-proxy.md)),
so the admin cookie stays first-party.

**Cost:** the three services cost nothing on these plans. **The model does cost money**: each
chat message is one or more calls to Claude Haiku. In the live test (Phase 6) a turn cost
US$ 0.0006 to 0.0009. The demo limits below cap the daily total. Also set a monthly spend limit
in the Anthropic console: it is the second guard, outside this code.

## 1. Database (Neon)

1. Create a project. Pick region **AWS US East 1 (N. Virginia)**, the same as the API below.
2. On the dashboard, under *Connect*, **turn off "Connection pooling"** and copy the connection
   string (`postgresql://…neon.tech/neondb?sslmode=require&channel_binding=require`).
   - Keep it as Neon shows it. The API converts it for asyncpg (`url_asyncpg` in `config.py`).
   - **Why the direct (unpooled) one:** Neon's pooler is PgBouncer in transaction mode, and
     asyncpg uses prepared statements, which do not survive that mode.

No manual SQL is needed. On every start, the API runs the migrations: migration 0004 creates
the `vector` extension. Then it reloads the demo data.

## 2. A shared secret for the proxy

Generate one random value. It goes into both Render and Vercel as `PROXY_SECRET`:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

**Why:** the API only sees Vercel's address. The web app sends the visitor's IP in a header,
and the API only believes that header if it comes with this secret. Without it, anyone could
send a different fake IP on every request and skip the per-visitor limit.

## 3. API (Render)

1. *Dashboard → New → Blueprint*, connect the GitHub repository. Render reads
   [`render.yaml`](../render.yaml).
2. Render asks for the `sync: false` values:
   - `DATABASE_URL`: the Neon string from step 1.
   - `PROXY_SECRET`: the value from step 2.
   - `CORS_ORIGINS`: `["https://<your-project>.vercel.app"]`. You can fill it in after step 4;
     only direct calls from a browser need it.
   - `ANTHROPIC_API_KEY`: your key. **It starts the spending.** For a demo without a model, set
     `LLM_PROVIDER=fake` instead and leave the key empty.
3. Wait for the deploy. Then open `https://horalista-api.onrender.com/health`. It must answer
   `{"status":"ok","database":"ok"}`. The name may differ: Render shows the URL.

`render.yaml` deploys a commit only after its CI passes (`autoDeployTrigger: checksPass`).

## 4. Web (Vercel)

1. *Add New → Project*, import the repository.
2. **Root Directory: `apps/web`**. Vercel detects Next.js.
3. Environment variables:
   - `API_URL` = the Render URL, with no trailing slash (for example
     `https://horalista-api.onrender.com`).
   - `PROXY_SECRET` = the value from step 2.
4. Deploy.

**`API_URL` is read when the app is built**, because Next.js resolves `rewrites` at build time.
If you change it, redeploy. Changing the variable alone does nothing.

## 5. Check it (manual list)

- [ ] `https://<web>/` lists both demo businesses.
- [ ] The chat answers. With a real model, the labels («consultando disponibilidad…») appear
      **while** the turn runs, not all at once at the end. That shows the stream is not buffered.
- [ ] A complete booking: ask → summary → «sí» → it appears in `/admin/agenda` (user `donpepe`,
      password `demo1234`, or `ADMIN_DEMO_PASSWORD`).
- [ ] «¿Se puede pagar con tarjeta?» answers from the payment policy, without file names; the
      conversation's trace in `/admin` shows the source (`politicas.md > …`).
- [ ] Cancelling with less than 24 h creates a proposal in *Por aprobar*, and approving it
      cancels the booking.
- [ ] `/admin` without logging in redirects to the login page. In DevTools, the `horalista_sesion`
      cookie is `HttpOnly` and `Secure`.
- [ ] Eleven wrong passwords in a row → «Demasiados intentos».
- [ ] With `DEMO_MENSAJES_IP_DIA=2` set temporarily on Render: the third message shows the limit
      message. Put the value back afterwards.
- [ ] Render's logs show JSON lines with `request_id`, and no stack traces after the checks
      above.

## Variables

API (Render). Everything else keeps the defaults in `config.py`.

| Variable | Value | Why |
|---|---|---|
| `APP_ENV` | `production` | Turns on the start-up checks below |
| `DATABASE_URL` | Neon string | Converted for asyncpg automatically |
| `SESSION_SECRET` | generated by Render | Signs the admin cookie. Required in production |
| `COOKIE_SECURE` | `true` | HTTPS-only cookie. Required in production |
| `PROXY_SECRET` | random, same as Vercel | Trust the visitor-IP header only from the web app |
| `CORS_ORIGINS` | `["https://<web>"]` | Only for direct browser calls |
| `LLM_PROVIDER` / `LLM_MODEL` | `anthropic` / `claude-haiku-5-5` | About 40 times cheaper than Opus; passed the evals |
| `ANTHROPIC_API_KEY` | your key | |
| `DEMO_MENSAJES_IP_DIA` | `30` | Messages per visitor per UTC day |
| `DEMO_MENSAJES_TOTAL_DIA` | `300` | All visitors together. Required in production with a real model |
| `DEMO_CONVERSACIONES_IP_DIA` | `20` | New conversations per visitor per day |
| `EMBEDDINGS_PROVIDER` | `none` | The local model does not fit in 512 MB |
| `ADMIN_DEMO_PASSWORD` | optional | Default `demo1234`, published in the README on purpose |

Web (Vercel): `API_URL` (set at build time) and `PROXY_SECRET`.

**The API refuses to start in production in these cases:**
- `SESSION_SECRET` is missing or is the development default;
- `COOKIE_SECURE` is not `true`;
- a real model is configured without `DEMO_MENSAJES_TOTAL_DIA`.

## Limitations of this setup

- **Cold start.** After 15 minutes without traffic, Render stops the API. The next visitor waits
  about a minute. Every start also reloads the demo data. That is on purpose: each session
  starts clean. A side effect: conversations and changes from earlier visitors disappear.
- **FAQ without the embedding model.** With `EMBEDDINGS_PROVIDER=none`, `responder_faq` uses
  Postgres full-text search in Spanish. That path is tested and also records its source, but it
  only matches shared words: «¿aceptan tarjeta?» finds «Formas de pago» only if the words
  overlap. The semantic search (top-3 8/10 in `test_modelo_local.py`) needs about 680 MB of RAM.
  Options: a 1 GB instance (paid), or an embeddings API.
- **The demo admin password is public.** Anyone can approve or reject the demo's proposals. The
  data is fictional and is reset on every start.
- **The per-visitor limit trusts Vercel's `X-Forwarded-For`.** Vercel sets that header itself.
  On another host in front of the web app, check how it handles it.
- **Direct calls to the API skip the per-visitor count.** The per-visitor count relies on the
  web app, which sends the visitor's IP with the shared secret. A request sent straight to Render
  is counted by the address the API sees, and on Render that is one of a few internal proxy
  addresses that rotate. So such a caller gets roughly a few times the per-visitor limit. The
  daily total (`DEMO_MENSAJES_TOTAL_DIA`) still caps the cost for everyone.

## First deploy (2026-12-01)

What was checked on the live URLs:
- **Chat with Claude Haiku.** A complete booking through the web app took 3 turns: availability,
  then the summary, then «sí». The booking appeared in the panel, made by the agent. The turns
  cost US$ 0.0017, 0.0012 and 0.0013.
- **Streaming through Vercel.** The events arrived as they happened (0.95 s, 2.46 s, 3.38 s,
  5.02 s, 6.19 s in the first turn), not all at the end, and without gzip.
- **Admin login through Vercel.** The cookie arrives with `HttpOnly; Secure; SameSite=lax`.
  Logging in without a session, or with a wrong password, gives 401.
- **The proxy secret matches on both sides.** Wrong logins through Vercel were all counted
  against the visitor's own IP, and the eleventh got 429.
- **A 502 on the first deploy.** One login during the first deploy got a 502. Render deployed the
  same commit twice: once when the Blueprint was created, and once more when its CI passed. The
  request arrived while the old instance was shutting down. Every request since then has
  succeeded.

Not checked: cancelling a booking with less than 24 h to go. It works locally and in the evals.
