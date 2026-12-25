# OpenSource Radar — AI Contribution Copilot

OpenSource Radar helps contributors discover real open-source issues on GitHub, audit risks before writing code, author manual or AI-assisted implementation plans, complete a self-reported readiness checklist, and open a **human-reviewed GitHub Compare URL** to create pull requests manually.

## Core Safeguards

- **Human-in-the-loop only**: OpenSource Radar **never** automatically opens pull requests, pushes branches, or contacts maintainers.
- **Explicit approval gate**: Generating a GitHub Compare URL (`POST /api/compare-url`) requires a 100% completed readiness checklist and an explicit confirmation checkbox (`explicit_approval: true`).
- **Google OIDC & Safe Server-Side OAuth**: Primary authentication uses Google OpenID Connect (`state`, `nonce`, `S256` PKCE, and server-verified ID tokens via `google-auth`) scoped by stable Google `sub` (`google:<sub>`, never email), server-side expiring single-use OAuth transaction references (cookies store only opaque `sid` and transaction IDs), post-await active SID checks preventing logout/disconnect/concurrent link races, HTTP-only session cookies with rotation and expiration, and fail-closed production `SESSION_SECRET` enforcement. GitHub linking is a separate optional consent step for signed-in Google users using minimal `read:user` scope only (unexpectedly broad `repo`/`public_repo` grants are rejected). All tokens remain strictly in server memory and never cross account boundaries.
- **Strict Public-Only Repository Enforcement**: Before fetching issues, PRs, reviews, git trees, file contents, or invoking Gemini, public endpoints (`/api/analyze/...`, `/api/files/...`, `/api/reviews/...`, `/api/plan`) perform a fresh, non-cached repository metadata check failing closed on `private`, `internal`, or unknown visibility so privileged server fallback tokens (`GITHUB_TOKEN`) or linked OAuth tokens can never expose non-public repositories. Search queries enforce `is:public`.
- **Evidence-Backed Triage**: Discovery distinguishes initial heuristics (`Needs Review` / `Blocked` — never claiming eligibility without deep verification) from deep analysis (`Blocked`, `Needs Review`, `Potentially Eligible (Approval Unverified)`), flagging `waiting-for-maintainer`, `approval-needed`, `claimed-in-comments`, `unresolved-design`, duplicate PRs, and missing guidelines.
- **Verified GSoC data**: Curated organizations in `backend/gsoc.py` reflect verified 2024–2026 Google Summer of Code archive participation (`summerofcode.withgoogle.com/programs/{year}/organizations`). **2027 organizations are not announced yet and are never assumed prematurely** (`GET /api/discover?mode=gsoc&year=2027` returns `0` results with an explicit notice).
- **Gemini optional**: `POST /api/plan` uses LangGraph + Gemini when `GEMINI_API_KEY` is configured and falls back cleanly to a deterministic checklist when absent or unavailable. All fetched repository text is treated strictly as untrusted data. Manual planning is always available.

---

## Features

- **Google Sign-In & Public Discovery Demo**: Dedicated Google OIDC sign-in landing page with clear setup instructions when unconfigured, or one-click **Public Discovery Demo** mode (`guest:...`, strictly isolated from Google accounts with zero automatic identity merging).
- **Live Public Issue Discovery & Explainable Triage**: Filter open, unassigned, non-archived GitHub issues by all 8 contribution types (`Bug Fix`, `New Feature`, `Documentation`, `Testing`, `Performance`, `Accessibility`, `Refactoring`, `Security`), 13 programming languages, difficulty (`Beginner`, `Intermediate`, `Advanced`), discovery mode (`General` vs `GSoC Curated`), GSoC year (`2024–2026`, plus unannounced `2027` guard), and keyword. Separates **Initial Heuristic Score** from conservative **Eligibility** (`Blocked`, `Needs Review`, `Potentially Eligible`), flags `waiting-for-maintainer` / `approval-needed` / `blocked` / `wip` labels, excludes automated maintenance dashboards, and distinguishes curated GSoC project repos from ordinary org namespace repos.
- **Deep Issue Analysis, Policy Discovery & File Suggestions**: Detects assigned issues, closed state, linked/potential duplicate open PRs (with core REST fallback on Search API rate limits), `claimed-in-comments` and `unresolved-design` comment signals, repository license, and bounded multi-doc guidelines/AI policies across `CONTRIBUTING.*`, `AGENTS.md`, `.github/copilot-instructions.md`, `.github/PULL_REQUEST_TEMPLATE.md`, and `README.*`. Automatically suggests relevant public source, docs, and test file paths from the issue and cached git tree.
- **Grounded Planning, Test Plans & Optional Draft Patch**: Policy-gated assisted planning (`POST /api/plan`) via Gemini/LangGraph or grounded fallback plan + editable manual workspace with dedicated Test Plan, Risk Notes, and optional copyable Candidate Draft Patch Proposal clearly marked `UNEXECUTED DRAFT ONLY`. Never executes downloaded code or auto-commits/forks/submits PRs.
- **Persistent Progress Pipeline & Checklist Evidence**: Tracks saved issues across 5 pipeline stages (`discovered` → `analyzing` → `planned` → `testing` → `ready`) with timestamps (`saved_at`, `stage_updated_at`) and per-item readiness checklist evidence notes + timestamps, persisted backwards-compatibly in SQLite (`backend/radar.db`) or Supabase PostgreSQL (`backend/schema.sql`).
- **Readiness Checklist & Compare URL**: Weighted 6-point verification (`policy`, `duplicate_checked`, `tests`, `lint`, `diff_reviewed`, `focused`) with contributor evidence notes plus explicit human confirmation to build a validated `https://github.com/<owner>/<repo>/compare/<base>...<fork>:<branch>?expand=1` link.
- **Account, Connected GitHub Dashboard & PR Review Feedback**: Signed-in Google users can optionally link GitHub (`read:user`) to browse their verified profile, public repositories, public PR history, and language-matched contribution opportunities (`GET /api/github/overview`). Unauthenticated **Read-Only Public Username PR Lookup** (`GET /api/contributions/public`) and PR review feedback inspection (`GET /api/reviews/{owner}/{repo}/{number}`) work without linking.

---

## Local Setup

### Prerequisites
- Python 3.13+ (existing virtualenv at `backend/.venv`)
- Node.js 20+ / `npm`

### 1. Backend (FastAPI)

Optional configuration: copy `backend/.env.example` to `backend/.env` and fill only the keys you want to enable (public discovery, analysis, SQLite persistence, and manual planning work with zero credentials).

- **Local Session Key Persistence**: When `SESSION_SECRET` is unset in local HTTP mode (`BACKEND_URL=http://localhost:8000`), the backend atomically generates a 256-bit random signing key once and persists it to `backend/.radar-session-key` (excluded by `.gitignore`). This keeps guest session cookies valid across backend restarts so saved issues, pipeline stages, and plans in `backend/radar.db` remain accessible. GitHub OAuth access tokens remain strictly in server memory and are never written to disk (re-sign in after a restart). In HTTPS production (`BACKEND_URL=https://...`), `SESSION_SECRET` must be explicitly configured.

```powershell
# From repository root (Windows PowerShell)
cd backend
..\backend\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

API health check: `http://127.0.0.1:8000/api/health`

### 2. Frontend (React + Vite + Tailwind)

```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

Open `http://localhost:5173`. Vite proxies `/api/*` requests to `http://127.0.0.1:8000` (`frontend/vite.config.js`).

---

## External Setup

### Google OAuth / OIDC Sign-In (Primary Account Auth)
1. Open [Google Cloud Console — APIs & Services → Credentials](https://console.cloud.google.com/apis/credentials) and configure the **OAuth consent screen** (External or Internal, scopes: `openid`, `email`, `profile`; add your test users if the app is in Testing mode).
2. Create an **OAuth client ID** of type **Web application**:
   - **Authorized JavaScript origins**: `http://localhost:5173` (and your Vercel URL in production)
   - **Authorized redirect URIs**: `http://localhost:8000/api/auth/google/callback` (and `https://<your-render-service>.onrender.com/api/auth/google/callback` in production)
3. Set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `FRONTEND_URL`, `BACKEND_URL`, and `SESSION_SECRET` (required in HTTPS production) in `backend/.env`. Keep local origins consistent (`http://localhost:5173` + `http://localhost:8000` or both `127.0.0.1`) so HttpOnly session cookies match redirect callbacks.
4. Restart the FastAPI backend. Without Google credentials, users can still choose **Continue with Public Discovery Demo**.

### GitHub OAuth & Rate Limits (Optional, Read-Only `read:user`)
- **Public Read Token (`GITHUB_TOKEN`)**: Optional personal read-only token in `backend/.env` to raise unauthenticated GitHub Search/REST limits (from 10 search req/min & 60 core req/hr to authenticated quotas). Radar still checks repository visibility freshly (uncached) before reading content and fails closed on private, internal, or unverified-visibility repos.
- **GitHub OAuth App (`GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`)** — optional separate link for signed-in Google users:
  1. Create a GitHub OAuth App in GitHub Developer Settings.
  2. Set **Homepage URL** to `http://localhost:5173` (or your Vercel URL).
  3. Set **Authorization callback URL** to `http://localhost:8000/api/auth/callback` (or `https://<your-render-service>.onrender.com/api/auth/callback`). Keep `FRONTEND_URL` and `BACKEND_URL` on the same hostname (`localhost`) locally so HttpOnly cookies are sent back on callback redirects.
  4. Radar requests only minimal `read:user` scope and rejects token grants reporting `repo` or `public_repo`. **Disconnect scope**: clicking Disconnect (`POST /api/auth/github/disconnect`) immediately clears Radar's in-memory GitHub token and rotates the session ID while keeping Google signed in; to revoke the GitHub-side OAuth grant itself, remove the app under **GitHub Settings → Applications → Authorized OAuth Apps**.
  5. Set `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `FRONTEND_URL`, `BACKEND_URL`, and a strong `SESSION_SECRET` in `backend/.env` (or Render env vars).

### Gemini AI Planning (Optional)
- Set `GEMINI_API_KEY` and optionally `GEMINI_MODEL=gemini-2.5-flash` in `backend/.env`.
- Without `GEMINI_API_KEY`, `POST /api/plan` returns a structured deterministic checklist instead of calling Gemini.

### Supabase Persistence (Optional)
- By default, `backend/store.py` uses local SQLite (`backend/radar.db`).
- To persist saved issues and plans in Supabase PostgreSQL:
  1. Open your Supabase project's **SQL Editor** and run [`backend/schema.sql`](backend/schema.sql).
  2. This creates `public.radar_saved` and `public.radar_plans` with Row Level Security (`RLS`) enabled and no anonymous access.
  3. Set `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` in `backend/.env` (backend-only; never expose the service-role key to the frontend).

### Celery + Redis Background Worker (Optional)
`backend/worker.py` defines the Celery app `radar` and task `radar.discover_matches` for periodic or queued public issue discovery. No external delivery/notification channel is configured by default.

1. Start a Redis server (local Docker/Memurai/WSL or managed Redis) and set `REDIS_URL=redis://localhost:6379/0` in `backend/.env`.
2. Start the worker from `backend/`:

```powershell
# Windows (solo pool required by Celery on Windows):
cd backend
..\backend\.venv\Scripts\celery.exe -A worker worker --loglevel=info --pool=solo

# Linux / macOS:
celery -A worker worker --loglevel=info
```

Example Python invocation:
```python
from worker import discover_matches
task = discover_matches.delay({"kind": "Bug Fix", "language": "Python", "mode": "gsoc", "year": 2026})
print(task.get(timeout=30))
```

---

## Deployment (Render + Vercel)

### Backend on Render (`render.yaml`)
- Uses [`render.yaml`](render.yaml) with `rootDir: backend`, build command `pip install -r requirements.txt`, start command `uvicorn main:app --host 0.0.0.0 --port $PORT`, and health check `/api/health`.
- Configure `FRONTEND_URL` (your Vercel URL), `BACKEND_URL` (your Render URL), `SESSION_SECRET`, and any optional GitHub/Gemini/Supabase/Redis secrets in Render Environment Variables.
- Production HTTPS automatically sets `https_only=True` and `same_site="none"` when `FRONTEND_URL` and `BACKEND_URL` are on different origins.

### Frontend on Vercel (`vercel.json`)
- [`vercel.json`](vercel.json) builds `frontend/` via Vite (`frontend/dist`) and handles SPA client routing.
- Set `VITE_API_URL=https://<your-render-service>.onrender.com` in Vercel Environment Variables (or add a `/api/:path*` rewrite pointing to your Render backend URL).

---

## Recorded Verification Results

All automated tests, production build, and live local HTTP/proxy smoke checks were run inside this workspace:

### Automated Test Suites & Build (V3 Google OIDC, Security Hardening & Conservative Triage)
- **Backend (`backend/.venv/Scripts/python.exe -m pytest -v backend/test_radar.py`)**: **37 passed** (unit + FastAPI `TestClient` + mocked Google OIDC / GitHub / Gemini / Celery checks covering private/internal/unknown repository fail-closed visibility guards across analyze/files/reviews/plan before content reads or Gemini with zero cache/metadata leak, rejection of unexpectedly broad `repo`/`public_repo` OAuth grants, server-side expiring single-use OAuth transactions with opaque cookie refs only, copied pre-callback cookie replay rejection, expired state, cross-session rejection, post-await active Google SID recheck preventing logout/disconnect/concurrent resurrection, Google OIDC PKCE + state + nonce + ID token verification & session rotation, Google-gated minimal `read:user` GitHub linking/disconnect + account isolation + `/api/github/overview`, waiting-for-maintainer / claimed-in-comments / unresolved-design / `AGENTS.md` conservative eligibility triage, persistent local `.radar-session-key` across backend reloads/restarts, `SESSION_SECRET` precedence, HTTPS production `SESSION_SECRET` enforcement, inaccessible/corrupt key fail-closed errors, isolated guest sessions & in-memory-only tokens, `.gitignore` exclusion, explainable score breakdown & age/activity signals, automated dashboard exclusion, stale/risky filtering & sort options, GSoC 2024–2026 vs 2027 rejection, listed GSoC project vs ordinary org repo distinction, all 8 contribution types, `analyze` edge cases & Search/tree rate-limit fallbacks, automatic source/test file suggestion & path traversal validation, grounded plan + unexecuted draft patch proposal, SQLite backwards-compatible legacy rows + pipeline stages + checklist evidence persistence, `/api/plan` safety gates, Gemini error fallback, `/api/readiness`, `/api/compare-url` approval gate, `/api/health` Google & GitHub OAuth metadata without secrets, `/api/contributions/public` read-only lookup, `/api/reviews`, `/api/files`, OAuth callback error handling, and `worker.discover_matches`).
- **Frontend (`npm.cmd test` in `frontend/`)**: **7 passed** (`App.test.jsx` via Vitest + React Testing Library verifying Google Sign-In landing view & unconfigured setup details + Public Discovery Demo mode transition, Account management view & disconnected GitHub read-only state, explainable score reasons, conservative eligibility badges & waiting-for-maintainer / `AGENTS.md` triage cues, sort/hide controls, disabled OAuth login + in-app setup panel, immediate stale-result clearing + out-of-order response cancellation when switching General -> GSoC, GSoC listed project vs ordinary org repo badges, suggested source/test paths + manual path validation + unexecuted draft patch + readiness evidence notes + persistent saved pipeline stages, explicit approval compare URL gating, read-only public PR lookup, and PR Review Feedback Inspector).
- **Frontend Production Build (`npm.cmd run build` in `frontend/`)**: Succeeded (`dist/index.html`, CSS, and JS bundles emitted).

### Remaining Manual Configuration & Known Limitations
- **Google OAuth / OIDC & GitHub OAuth Credentials**: Live provider authentication against Google and GitHub requires setting real `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and (optionally) `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` in `backend/.env`. All OIDC and GitHub linking flows in the test suite are verified against mocked provider responses until configured locally.
- **Public GitHub API Quotas**: Unauthenticated GitHub API requests are subject to GitHub's standard public quotas (60 core REST requests/hour and 10 Search requests/minute). When GitHub tree or search endpoints hit `429`, OpenSource Radar degrades gracefully (falling back to timeline + recent open PRs for duplicates, and empty auto-suggestions with manual path entry).
- **Self-Attestation & Untrusted Text**: Readiness checklists and evidence notes are contributor self-attestations; OpenSource Radar never clones repositories or executes untrusted code locally, and treats fetched README/`CONTRIBUTING`/`AGENTS.md`/issue text as untrusted data.
- **Interactive Chrome DevTools**: Automated live browser inspection (`mcp_chrome_devtools`) could not attach in this environment because Chrome remote debugging (`DevToolsActivePort`) was not enabled; live UI verification via local Vite/FastAPI HTTP requests is recorded below.

### Live Local Smoke Test (FastAPI `:8000` + Vite `:5173` Proxy)
Verified against live running local Vite (`http://127.0.0.1:5173`) and FastAPI (`http://127.0.0.1:8000`) servers plus live public GitHub APIs:
- `GET /` (`200 OK`) and `GET /api/health` (`200 OK`: `status: "ok"`, `google_oauth: false`, `google_callback_url: "http://localhost:8000/api/auth/google/callback"`, `google_origin: "http://localhost:5173"`, `github_oauth: false`, `oauth_callback_url: "http://localhost:8000/api/auth/callback"`, `github_scope: "read:user"`)
- `GET /api/me` (`200 OK`: `authenticated: false`, `github_connected: false`), `GET /api/auth/google` (`503` unconfigured prompt), `GET /api/auth/github` & `GET /api/github/overview` (`401` requiring Google Sign-In first)
- `GET /api/discover?mode=gsoc&year=2027` (`200 OK`: `items: []`, `total: 0`, explicit non-assumption message)
- `GET /api/discover?mode=gsoc&year=2026` (`200 OK`: `filtered_automated: 2` excluded automated issues, returned heuristic discovery results with `eligibility.status: "needs_review"`, `basis: "discovery_heuristic_only"`)
- `GET /api/analyze/apache/logging-log4j2/3423` (`200 OK`: `score: 35`, `eligibility.status: "blocked"` citing open duplicate PR `#4588`, waiting-for-maintainer label warning, and discovered `AGENTS.md` + `.github/pull_request_template.md` supplemental policy docs without claiming dedicated `CONTRIBUTING` present)
- `GET /api/contributions/public?username=octocat` (`200 OK`: `mode: "public_lookup"`, `authenticated: false`, `counts: {"open": 5, "merged": 0, "closed": 3}`, `total: 8`)
