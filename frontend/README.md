# LinkForge frontend

React 19, Vite, TypeScript, React Router, Recharts and CSS Modules. The only API client is the native `fetch` wrapper in `src/shared/api/client.ts`. The design rationale is in `docs/frontend/2026-11-21-design-directions.md`.

## Run locally (dev)

```powershell
# 1. Backend dev stack (existing volumes are reused; nothing is recreated)
docker compose -f compose.dev.yml up -d postgres api nginx

# 2. Frontend (from frontend/)
npm install
npm run dev          # http://127.0.0.1:5173/app/
```

- **Proxying:** Vite forwards `/api` and `/health` to the dev API at `http://127.0.0.1:8000`, so the session cookie is same-origin.
- **CSRF check:** the API requires `Origin == ALLOWED_ORIGIN`. The dev proxy rewrites `Origin` to `LINKFORGE_ALLOWED_ORIGIN` (default `http://127.0.0.1:8000`, which matches the dev `.env`), but only for requests coming from the Vite page itself. Any other origin still gets 403.
- **Environment overrides:**
  - `LINKFORGE_API`: the API URL.
  - `LINKFORGE_ALLOWED_ORIGIN`: the Origin value the proxy sends.
  - `LINKFORGE_PUBLIC_HOST`: the short-link host shown before your first link exists. The default is `localhost:18080`.

## Checks

```powershell
npm run typecheck    # app + node configs
npm test             # Vitest unit tests (API client, formatting/validation helpers)
npm run build        # typecheck + production build to dist/
npm run e2e          # Playwright full journey, desktop + mobile (needs both servers running)
```

- **Accounts:** each E2E run registers one throwaway account.
- **Registration limit:** the backend allows 10 registrations per IP per hour. To run again inside that window, reuse a previous run's account:
  ```powershell
  $env:E2E_STAMP="<stamp>"; $env:E2E_SKIP_REGISTER="1"; npm run e2e
  ```
- **Windows path casing:** run Vitest from a `C:\…` path, not `c:\…`. With a lowercase drive letter, Vitest loads two copies of itself and every suite fails with "failed to find the current suite".

## Not wired yet (deliberately)

- **Nginx doesn't serve the built app yet.** It still mounts `infra/nginx/app-placeholder` at `/app/`. To serve the real SPA, mount `frontend/dist` there instead. The `try_files` fallback to `/app/index.html` already supports client-side routes. Then set `ALLOWED_ORIGIN` to the public origin, for example `http://localhost:18080`.
- **Backend gaps the UI works around and labels openly:**
  - There is no account-wide daily click series, so the dashboard chart sums your top 5 links.
  - There are no lifetime totals, so the UI shows 30-day and per-range totals.
  - There is no count endpoint, so the dashboard pages through `GET /links`.
  - There is no config endpoint for `PUBLIC_HOST`, so the host is read from `short_url`.
