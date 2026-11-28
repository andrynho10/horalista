# ADR 0009: Admin session in a signed httpOnly cookie, web app as a same-origin proxy

- **Status:** accepted
- **Date:** 2026-11-28

## Context

The admin panel shows customer phone numbers and can approve changes to the agenda, so it needs
a login. It is a demo with one user per business, not a product with sign-up, password reset or
roles. The web app (Next.js) and the API (FastAPI) run as separate processes, and in production
they will be on different hosts (Vercel and Render/Fly.io).

## Decision

- **Passwords:** Argon2id (`argon2-cffi`). A failed lookup still verifies against a dummy hash,
  so a wrong username takes as long as a wrong password and does not reveal which users exist.
- **Session:** a cookie with the admin's id and a timestamp, signed with `itsdangerous`
  (`SESSION_SECRET`) and expiring after `sesion_horas`. It is `httpOnly`, so JavaScript cannot
  read it, and `SameSite=Lax`. In production it is also `Secure`. The API refuses to start with
  `APP_ENV=production` if the secret is the development default or the cookie is not `Secure`.
- **Scope:** every `/admin` endpoint takes the business from the logged-in admin
  (`admin.negocio_id`), never from the URL or the body. Another business's conversation returns
  404, the same as a missing one.
- **Same origin:** the browser only talks to the web app. Next.js forwards `/api/*` to FastAPI
  (`rewrites`). The cookie is therefore first-party, and the browser never makes a cross-site
  request. CORS stays configured, but only for direct calls to the API.

## Alternatives considered

- **JWT in `localStorage`.** It is readable by any script on the page, so one XSS steals the
  session. It also cannot be revoked before it expires, unless a server-side denylist is added.
- **A server-side session table.** It allows instant logout everywhere and listing active
  sessions. That is not needed for one demo user per business. The signed cookie needs no table
  and no cleanup job.
- **Calling the API directly from the browser (cross-origin).** It needs `SameSite=None`
  cookies, which browsers increasingly block as third-party cookies, plus a CORS preflight on
  every POST.
- **An auth library or provider (Auth.js, Clerk).** Real features (OAuth, MFA), but more
  moving parts than a demo login needs, and the session handling would no longer be visible in
  this code.

## Consequences

- Logout deletes the cookie, but a stolen cookie stays valid until it expires (8 h). Changing
  `SESSION_SECRET` invalidates every session at once.
- If the admin row disappears (for example after a re-seed), the cookie points to nothing and
  the API answers 401.
- Next.js resolves `rewrites` at build time, so `API_URL` is a build argument of the web image.
- There is no CSRF token. `SameSite=Lax` keeps the cookie off cross-site POSTs, and every state
  change is a POST (GETs only read). A state-changing GET, or an embedded admin page on another
  site, would need a token.
- Login has no rate limit yet. The public demo limit is planned for Phase 8.
