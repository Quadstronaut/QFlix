# qflix-dash

The public QFlix home page: a SvelteKit app served by `adapter-node` as the user service `qflix-dash.service`, on a loopback port behind the box's nginx.

It shows the service tiles, Plex and Seerr status, and the stack's own CPU and RAM use. Members can sign in with Plex and send a support message to the operator. It never shows another tenant's processes or anyone's viewing activity (requirements FR-DASH-01, FR-DASH-02 and FR-PRIV-01 in [`REQUIREMENTS.md`](../../REQUIREMENTS.md)).

## Layout

| Path | What |
|---|---|
| `src/routes/+page.svelte` | The board |
| `src/routes/api/` | `status`, `usage`, `me`, `support`, `auth/plex/start` and `auth/plex/callback` |
| `src/routes/healthz/` | Liveness answer |
| `src/lib/server/` | Server-only code: config (`env.ts`), Plex, membership, session cookie, rate limit, status |
| `tests/e2e/` | Playwright test |

## Work on it

From `apps/qflix-dash`, with Node 22.17 or newer:

```bash
npm install
npm run dev        # local development server
npm test           # vitest unit tests
npm run check      # svelte-check; CI does not run this, so run it yourself
npm run build      # production build in build/
```

Settings come from environment variables; the full list is in `src/lib/server/env.ts`. All have defaults, so the page starts without secrets, but the parts that need Plex, Seerr or Discord do not work.

## Deploy

From the repo root on the workstation, with `secrets/` filled and outside the Monday 11:00-15:00 UTC window:

```bash
bash scripts/configure/90-qflix-dash-install.sh
```

It builds here, copies `build/` to the box, writes the environment file, restarts the service and checks that the served page's assets resolve. `~/secrets/qflix-dash.discord_webhook` must already be on the box.

The Node version on the box is pinned in [`versions.env`](../../versions.env) (`QFLIX_DASH_NODE_VERSION`).

If the page loads but nothing on it works, the running process is older than the files: restart `qflix-dash.service`. The `dash-asset-integrity` canary watches for this.
