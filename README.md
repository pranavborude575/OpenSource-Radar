# OpenSource Radar — AI Contribution Copilot

OpenSource Radar helps contributors discover real open-source issues on GitHub, audit risks before writing code, author manual or AI-assisted implementation plans, complete a self-reported readiness checklist, and open a **human-reviewed GitHub Compare URL** to create pull requests manually.

## Core Safeguards

- **Human-in-the-loop only**: OpenSource Radar **never** automatically opens pull requests, pushes branches, or contacts maintainers.
- **Explicit approval gate**: Generating a GitHub Compare URL (`POST /api/compare-url`) requires a 100% completed readiness checklist and an explicit confirmation checkbox (`explicit_approval: true`).
- **Safe server-side OAuth**: GitHub OAuth access tokens remain strictly in server memory; the browser session cookie stores only an opaque session ID (`sid`).
- **Verified GSoC data**: Curated organizations in `backend/gsoc.py` reflect verified 2024–2026 Google Summer of Code archive participation (`summerofcode.withgoogle.com/programs/{year}/organizations`). **2027 organizations are not announced yet and are never assumed prematurely** (`GET /api/discover?mode=gsoc&year=2027` returns `0` results with an explicit notice).
- **Gemini optional**: `POST /api/plan` uses LangGraph + Gemini when `GEMINI_API_KEY` is configured and falls back cleanly to a deterministic checklist when absent or unavailable. Manual planning is always available.

---

## Features

- **Live Public Issue Discovery & Explainable Triage**: Filter open, unassigned, non-archived GitHub issues by all 8 contribution types (`Bug Fix`, `New Feature`, `Documentation`, `Testing`, `Performance`, `Accessibility`, `Refactoring`, `Security`), 13 programming languages, difficulty (`Beginner`, `Intermediate`, `Advanced`), discovery mode (`General` vs `GSoC Curated`), GSoC year (`2024–2026`, plus unannounced `2027` guard), and keyword. Includes explainable score breakdowns (concrete label, description, assignment, age/activity, and discussion-volume evidence), explicit verification status strips distinguishing unchecked/partial checks from verified status, user-selectable sorting (`score`, `updated`, `newest`, `comments_asc`), `Hide Stale (>180d)` and `Hide Risky` toggles, automated dashboard exclusion, and GSoC listed-project vs ordinary org-repo distinction.
- **Deep Issue Analysis & Actionable File Suggestions**: Detects assigned issues, closed state, linked/potential duplicate open PRs (with core REST fallback on Search API rate limits), repository license, `CONTRIBUTING` guidelines, and maintainer AI-policy mentions. Automatically suggests relevant public source, docs, and test file paths from the issue title/body and cached repository git tree (with explainable match reasons and GitHub source links), while validating manual path overrides.
- **Grounded Planning, Test Plans & Optional Draft Patch**: Policy-gated assisted planning (`POST /api/plan`) via Gemini/LangGraph or grounded fallback plan + editable manual workspace with dedicated Test Plan, Risk Notes, and optional copyable Candidate Draft Patch Proposal clearly marked `UNEXECUTED DRAFT ONLY`. Never executes downloaded code or auto-commits/forks/submits PRs.
- **Persistent Progress Pipeline & Checklist Evidence**: Tracks saved issues across 5 pipeline stages (`discovered` → `analyzing` → `planned` → `testing` → `ready`) with timestamps (`saved_at`, `stage_updated_at`) and per-item readiness checklist evidence notes + timestamps, persisted backwards-compatibly in SQLite (`backend/radar.db`) or Supabase PostgreSQL (`backend/schema.sql`).
- **Readiness Checklist & Compare URL**: Weighted 6-point verification (`policy`, `duplicate_checked`, `tests`, `lint`, `diff_reviewed`, `focused`) with contributor evidence notes plus explicit human confirmation to build a validated `https://github.com/<owner>/<repo>/compare/<base>...<fork>:<branch>?expand=1` link.
- **Contribution Dashboard, Public PR Lookup & PR Review Feedback**: Lists real PRs authored by the connected OAuth user (`GET /api/contributions`). When OAuth is unconfigured, login remains disabled and an in-app OAuth Setup panel displays the required callback URL and env var names (no secrets), alongside a **Read-Only Public Username PR Lookup** (`GET /api/contributions/public`) without impersonation or login claims, plus PR review feedback inspection (`GET /api/reviews/{owner}/{repo}/{number}`).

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

### GitHub OAuth & Rate Limits (Optional)
- **Public Read Token (`GITHUB_TOKEN`)**: Optional personal read-only token in `backend/.env` to raise unauthenticated GitHub Search/REST limits (from 10 search req/min & 60 core req/hr to authenticated quotas).
- **GitHub OAuth App (`GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`)**:
  1. Create a GitHub OAuth App in GitHub Developer Settings.
  2. Set **Homepage URL** to `http://localhost:5173` (or your Vercel URL).
  3. Set **Authorization callback URL** to `http://localhost:8000/api/auth/callback` (or `https://<your-render-service>.onrender.com/api/auth/callback`).
  4. Set `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `FRONTEND_URL`, `BACKEND_URL`, and a strong `SESSION_SECRET` in `backend/.env` (or Render env vars).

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

### Automated Test Suites & Build (v2 Session Persistence & Quality Pass)
- **Backend (`backend/.venv/Scripts/python.exe -m pytest -v backend/test_radar.py`)**: **30 passed** (unit + FastAPI `TestClient` + mocked GitHub/Gemini/Celery checks covering persistent local `.radar-session-key` across backend reloads/restarts, `SESSION_SECRET` precedence, HTTPS production `SESSION_SECRET` enforcement, inaccessible/corrupt key fail-closed errors, isolated guest sessions & in-memory-only OAuth tokens, `.gitignore` exclusion, explainable score breakdown & age/activity signals, automated dashboard exclusion, stale/risky filtering & sort options, GSoC 2024–2026 vs 2027 rejection, listed GSoC project vs ordinary org repo distinction, all 8 contribution types, `analyze` edge cases & Search/tree rate-limit fallbacks, automatic source/test file suggestion & path traversal validation, grounded plan + unexecuted draft patch proposal, SQLite backwards-compatible legacy rows + pipeline stages + checklist evidence persistence, `/api/plan` safety gates, Gemini error fallback, `/api/readiness`, `/api/compare-url` approval gate, `/api/health` OAuth metadata, `/api/contributions/public` read-only lookup, `/api/reviews`, `/api/files`, OAuth callback error handling, and `worker.discover_matches`).
- **Frontend (`npm.cmd test` in `frontend/`)**: **6 passed** (`App.test.jsx` via Vitest + React Testing Library verifying path validation, URL parsing, explainable score reasons, verification status pills, sort/hide controls, disabled OAuth login + in-app setup panel, immediate stale-result clearing + out-of-order response cancellation when switching General -> GSoC, GSoC listed project vs ordinary org repo badges, suggested source/test paths + manual path validation + unexecuted draft patch + readiness evidence notes + persistent saved pipeline stages, explicit approval compare URL gating, read-only public PR lookup, and PR Review Feedback Inspector).
- **Frontend Production Build (`npm.cmd run build` in `frontend/`)**: Succeeded (`dist/index.html`, CSS, and JS bundles emitted).

### Known Limitations & Honest Safeguards
- Unauthenticated GitHub API requests are subject to GitHub's standard public quotas (60 core REST requests/hour and 10 Search requests/minute). When GitHub tree or search endpoints hit `429`, OpenSource Radar degrades gracefully (falling back to timeline + recent open PRs for duplicates, and empty auto-suggestions with manual path entry).
- Readiness checklists and evidence notes are contributor self-attestations; OpenSource Radar never clones repositories or executes untrusted code locally.
- Interactive Chrome DevTools inspection (`chrome-devtools` MCP) could not attach in this environment because Chrome remote debugging (`DevToolsActivePort`) was not enabled.

### Live Local Smoke Test (FastAPI `:8000` + Vite `:5173` Proxy)
Verified end-to-end against live public GitHub APIs via the Vite `/api` proxy:
- `GET /` (`200 OK`) and `GET /api/health` (`200 OK`: `status: "ok"`, `github_oauth: false`, `oauth_callback_url: "http://localhost:8000/api/auth/callback"`, `oauth_required_env: ["GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET", "FRONTEND_URL", "BACKEND_URL"]`)
- `GET /api/catalog` (`200 OK`: 8 contribution types, verified GSoC years `[2026, 2025, 2024]`, 8 organizations including `mesa` with `['mesa/mesa', 'mesa/mesa-geo']`)
- `GET /api/discover?mode=gsoc&year=2027` (`200 OK`: `items: []`, `total: 0`, explicit non-assumption message)
- `GET /api/discover?mode=gsoc&year=2026` (`200 OK`: `filtered_automated: 3` excluded automated `Dependency Dashboard` / `Test Dashboard` issues, returned 30 human issues with `mesa/mesa` & `mesa/mesa-geo` labeled `GSoC 2026 Listed Project Repo`)
- `GET /api/contributions/public?username=octocat` (`200 OK`: `mode: "public_lookup"`, `authenticated: false`, `counts: {"open": 5, "merged": 0, "closed": 3}`, `total: 8`)
- `GET /api/analyze/apache/datafusion-python/1728` (`200 OK`: detected 3 open duplicate PRs and missing `CONTRIBUTING` warning)
- `GET /api/files/apache/datafusion-python` (`200 OK`: returned 200 public repository file paths)
- `POST/GET/DELETE /api/saved` & `POST/GET /api/plans/...` (`200 OK` via Vite proxy with origin check)
- `POST /api/readiness` & `POST /api/compare-url` (`400` blocked without explicit approval; `200` with `auto_submitted: false` and valid GitHub Compare URL when approved)
- `GET /api/contributions` (`200 OK`: `connected: false, items: []` when unauthenticated) & `GET /api/reviews/django/django/18000` (`200 OK`, state `merged`)

> Note: Interactive Chrome DevTools inspection (`chrome-devtools` MCP) could not attach because Chrome remote debugging (`DevToolsActivePort`) is not enabled in this environment.
