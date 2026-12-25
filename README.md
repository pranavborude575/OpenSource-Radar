# OpenSource Radar — AI Contribution Copilot

**[Open Radar live](https://open-source-radar-flame.vercel.app/)**

The hosted application runs on Vercel with a Render FastAPI backend and Supabase storage. Sign in with your own Radar or Google account, then optionally connect your own GitHub account for read-only contribution insights. The free Render instance may take around a minute to wake after inactivity. Email registration and recovery are limited until a verified sending domain is configured; Google sign-in is the recommended path.

OpenSource Radar helps contributors find beginner-friendly open-source issues on GitHub, verify repository rules before writing code, prepare manual or AI-assisted implementation plans, and open a **human-reviewed GitHub Compare URL** to submit pull requests manually.

---

## Core Safeguards

- **Authentication Gate**: Unauthenticated visitors see only the sign-in / registration screen; all dashboard, discovery, analysis, workspace, saved pipeline, and PR review APIs require an authenticated session (`401 Unauthorized` otherwise).
- **Email + Radar Password & Google OIDC Auth**:
  - Local accounts store salted **Argon2id** (`argon2-cffi`) password hashes and single-use, expiring SHA-256-hashed verification and password-reset tokens (`auth_tokens` / `radar_auth_tokens`).
  - Google OpenID Connect (`state`, `nonce`, `S256` PKCE, and server-verified ID tokens via `google-auth`) uses server-side expiring single-use transactions (`oauth_transactions`) and preserves existing Google data keyed by `google:<sub>`.
  - **Persistent Encrypted Server Sessions**: Opaque session IDs live in signed HTTP-only cookies, while server sessions persist across backend restarts in SQLite (`sessions`) locally or Supabase PostgreSQL (`public.radar_sessions`). Session keys are stored only as SHA-256 hashes (`sid_hash`), session rotation atomically revokes prior sessions, and optional GitHub OAuth tokens are encrypted at rest with HKDF-SHA256 + Fernet (`v1:...`).
  - **Automatic Stale-Session Recovery**: Protected API `401` responses tagged `X-Radar-Auth-Error: session_expired` (plus tab focus/visibility checks) clear cached client state and CSRF tokens and return to Login with a clear notice, without logging users out on invalid login attempts or upstream GitHub `401` token errors (`X-Radar-Auth-Error: github_token`).
  - Email and Google accounts **never** auto-link merely because emails match; explicit verified ownership linking is available in Settings.
  - All mutating endpoints enforce per-session **CSRF** (`X-CSRF-Token` + `Origin`/`Referer`) checks and auth routes enforce sliding-window rate limits (`429`).
- **Human-in-the-Loop PR Gate**: OpenSource Radar **never** automatically forks repositories, opens pull requests, pushes branches, executes downloaded repository code, or contacts maintainers. `POST /api/compare-url` requires a 100% readiness checklist plus `explicit_approval: true`.
- **Strict Public-Only Repository Enforcement**: Before fetching issues, PRs, reviews, git trees, file contents, or invoking Gemini, public endpoints perform a fresh, non-cached repository visibility check failing closed on `private`, `internal`, or unknown visibility. Search queries enforce `is:public`, and GitHub OAuth rejects unexpectedly broad `repo`/`public_repo` grants.
- **Verified GSoC Organizations Only**: Curated organizations in `backend/gsoc.py` reflect verified 2024–2026 Google Summer of Code archives. **2027 organizations are never assumed prematurely** (`GET /api/discover?mode=gsoc&year=2027` returns `0` results with an explicit notice).
- **Gemini Optional & Untrusted Repo Text**: `POST /api/plan` uses LangGraph + Gemini when `GEMINI_API_KEY` is configured and falls back cleanly to a deterministic checklist otherwise. All repository text is wrapped cleanly as untrusted data.

---

## Features

- **Clean Sign-In, Registration, Email Verification & Password Recovery**: Password show/hide toggle, client + server password strength rules (`8+` chars, uppercase, lowercase, digit), mismatch & duplicate email rejection, prominent **Forgot password?** / reset workflow, **Continue with Google**, and user-friendly availability notices when OAuth or email delivery is not configured (keeping technical setup instructions inside Settings & README instead of cluttering the Login screen).
- **Simplified 5-Tab Workspace + Light & Dark Mode**:
  - **Dashboard**: Welcome summary, saved/PR overview counts, and top recommended issues scored out of `100` with concise explanations and `Potentially Eligible` / `Needs Review` / `Blocked` labels.
  - **Explore**: Keyword, contribution type, language, difficulty, and General vs GSoC filters with out-of-order request cancellation and clean score explanations.
  - **Workspace**: Issue score out of `100`, simple eligibility summary, target file suggestions + safe path validation, preparation notes & pipeline stage persistence, plus expandable sections for **Risk & Policy Details**, **AI Plan & Draft Patch**, and **PR Readiness Checklist & Compare Link**.
  - **My Contributions**: Unified Saved Issues pipeline (`discovered` → `analyzing` → `planned` → `testing` → `ready`), optional read-only GitHub PR history/repos/opportunities, unauthenticated public username lookup, and PR Review Feedback Inspector.
  - **Settings**: Account profile, explicit Google/password linking, optional read-only GitHub link/disconnect, persisted Light/Dark theme toggle (respecting system preference initially), and Sign Out.

---

## Local Setup

### Prerequisites

- Python 3.13+ and pip
- Node.js 20+ and npm
- Your own Google OAuth application, or an email provider configured for account
  verification. Radar starts without optional integration credentials, but
  protected features require sign-in; email accounts remain pending until
  verified. GitHub OAuth, Gemini, Supabase and Redis are optional.

Clone the repository:

```bash
git clone https://github.com/pranavborude575/OpenSource-Radar.git
cd OpenSource-Radar
```

### 1. Backend (FastAPI)

From the repository root, create a fresh virtual environment, install the
dependencies and copy the example configuration:

**Windows PowerShell**

```powershell
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

**macOS / Linux**

```bash
cd backend
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

Configure your own sign-in integration in `backend/.env` using the instructions
below. Never commit that file or share its values. Start the backend from the
`backend/` directory:

```powershell
# Windows PowerShell
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

```bash
# macOS / Linux
.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

When `SESSION_SECRET` is unset for local HTTP (`BACKEND_URL=http://localhost:8000`),
the backend generates and persists a 256-bit signing key in the ignored
`backend/.radar-session-key` file. HTTPS production requires an explicit
`SESSION_SECRET`.

### 2. Frontend (React + Vite + Tailwind)

In a second terminal, from the repository root:

```bash
cd frontend
npm ci
npm run dev
```

On Windows, use `npm.cmd` instead if your PowerShell execution policy prevents
`npm` from running. Open **http://localhost:5173**. Vite proxies `/api/*` to
`http://127.0.0.1:8000`; keep the hostname consistent with `FRONTEND_URL` and
`BACKEND_URL` for session cookies and OAuth callbacks. The backend health endpoint
is at `http://localhost:8000/api/health`.

### 3. Run tests and build

In `backend/`, run:

```bash
# macOS / Linux
.venv/bin/python -m pytest -v test_radar.py
```

```powershell
# Windows PowerShell
.\.venv\Scripts\python.exe -m pytest -v test_radar.py
```

In `frontend/`, run:

```bash
npm test
npm run build
```

---

## External Configuration (`backend/.env`)

### Google OAuth / OIDC
1. Configure OAuth consent screen (`openid`, `email`, `profile`) and create a **Web application** OAuth Client ID in [Google Cloud Console → Credentials](https://console.cloud.google.com/apis/credentials).
2. Add **Authorized JavaScript origin**: `http://localhost:5173` (and your Vercel URL in production).
3. Add **Authorized redirect URI**: `http://localhost:8000/api/auth/google/callback` (and your Render URL + `/api/auth/google/callback` in production).
4. Set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `FRONTEND_URL`, and `BACKEND_URL` in `backend/.env`.

### Email Delivery — Resend (Recommended for Render) or Local SMTP (Verification & Password Reset)
- **Resend HTTPS API (`EMAIL_PROVIDER=resend`)**: Recommended for Render Free deployments (outbound SMTP ports `25`, `465`, and `587` are blocked on Render Free). Set `EMAIL_PROVIDER=resend`, `RESEND_API_KEY`, and `RESEND_FROM` (`OpenSource Radar <onboarding@resend.dev>` for initial sandbox tests or a verified Resend domain). Radar sends email over HTTPS `POST https://api.resend.com/emails` with sanitized error handling.
- **Local SMTP (`EMAIL_PROVIDER=smtp`)**: Set `SMTP_HOST`, `SMTP_PORT` (`587` TLS or `465` SSL), `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_USE_TLS=true`, and `SMTP_USE_SSL=false` in `backend/.env`.
- Without valid Resend or SMTP prerequisites, registration returns `email_sent: false` (never faking email delivery), and `/api/auth/forgot-password` & `/api/auth/resend-verification` always return non-enumerating generic confirmations when delivery is active.

### GitHub OAuth (Optional, Read-Only `read:user`) & Rate Limits
- **`GITHUB_TOKEN`** (optional): Raises public GitHub API quotas; all repo endpoints still verify public visibility freshly before fetching content.
- **GitHub OAuth App** (`GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`):
  - **Homepage URL**: `http://localhost:5173`
  - **Authorization callback URL**: `http://localhost:8000/api/auth/callback`
  - Radar requests only `read:user` scope and rejects token grants reporting `repo` or `public_repo`. Disconnecting clears Radar's encrypted server session token and rotates `sid`; revoke app grants permanently under GitHub Settings → Applications → Authorized OAuth Apps.

### Gemini AI & Supabase & Celery (Optional)
- **Gemini**: Set `GEMINI_API_KEY` and `GEMINI_MODEL=gemini-2.5-flash`.
- **Supabase PostgreSQL**:
  - **Important — Why `Authentication → Users` is empty**: Radar authenticates directly via custom Google OIDC (`google:<sub>`) and Argon2id password accounts stored in **Table Editor → `public.radar_users`**, preserving all existing user IDs and saved contribution records without storing Google passwords or auto-merging identities.
  - **Fresh Setup**: Run [`backend/schema.sql`](backend/schema.sql) in the Supabase SQL Editor (creates `radar_saved`, `radar_plans`, `radar_users`, `radar_auth_tokens`, and `radar_sessions` with RLS enabled and `service_role`-only grants).
  - **Existing V4 Live Databases**: Run the additive idempotent migration [`backend/migrations/v5_sessions.sql`](backend/migrations/v5_sessions.sql) in Supabase SQL Editor to add `public.radar_sessions` with RLS enabled and strict `service_role` privileges (`revoke all ... from public, anon, authenticated`) without altering existing tables destructively.
  - Configure `SUPABASE_URL`, either legacy `SUPABASE_SERVICE_ROLE_KEY` (`eyJ...` JWT) or new `SUPABASE_SECRET_KEY` (`sb_secret_...`, sent strictly in the `apikey` header for PostgREST), and optionally `SESSION_ENCRYPTION_KEY` (or let HKDF derive it from `SESSION_SECRET`). Do **not** install `@supabase/server` (Node.js/Edge only) or put `SUPABASE_PUBLISHABLE_KEY` / secrets in the React frontend.
- **Celery + Redis**: Set `REDIS_URL=redis://localhost:6379/0` and start `..\backend\.venv\Scripts\celery.exe -A worker worker --loglevel=info --pool=solo` inside `backend/`.

---

## Deployment (Render + Vercel)

- **Render (`render.yaml`)**: Set `FRONTEND_URL`, `BACKEND_URL`, `SESSION_SECRET` (plus optional `SESSION_ENCRYPTION_KEY`), `EMAIL_PROVIDER=resend` + `RESEND_API_KEY` + `RESEND_FROM`, and desired OAuth/Gemini/Supabase env vars (`sync: false` keeps secrets out of git). HTTPS sets `https_only=True` and `same_site="none"` for cross-origin frontends.
- **Vercel (`vercel.json`)**: Builds `frontend/dist`. Configure `VITE_API_URL=https://<your-render-service>.onrender.com`.

> **Self-hosting or deploying a fork?** The linked live demo and the `/api/*` rewrite in the checked-in `vercel.json` currently refer to the original Radar deployment. Before deploying your own fork, replace that rewrite destination with **your own** backend URL (or configure and use your own separate-origin API URL without the original rewrite). Do not send a fork's user data or credentials to the original project's API. Use your own Render service, OAuth apps, mail provider and database; the demo credentials are not shared.

---

## Recorded Verification Results

### Automated Suites & Production Build
- **Backend (`backend\.venv\Scripts\python.exe -m pytest -v backend\test_radar.py`)**: **44 passed** covering persistent SQLite & mocked Supabase `radar_sessions` across restarts (hashed `sid_hash`, HKDF-Fernet encrypted GitHub token, atomic revocation, key-mismatch fail-closed), both `SUPABASE_SERVICE_ROLE_KEY` (JWT Bearer) and `SUPABASE_SECRET_KEY` (`sb_secret_...` `apikey`-only PostgREST header), Resend HTTPS email delivery & non-enumerating generic error responses (`forgot-password`/`resend-verification`, honest `email_sent: false` on failure), private/internal/unknown repository fail-closed visibility checks, broad OAuth scope rejection, server-side expiring single-use OAuth transactions & post-await SID rechecks, unauthenticated `401` enforcement (`X-Radar-Auth-Error: session_expired`), registration validation, salted Argon2id hashing (`$argon2id$`), missing delivery honest status, password reset single-use tokens + session revocation, rate limiting (`429`), CSRF (`403`) checks, V3 `google:<sub>` data preservation, non-auto-merging email vs Google accounts + explicit linking, GSoC 2024–2026 vs 2027 empty guard, waiting-for-maintainer & `AGENTS.md` triage, path validation, readiness checklist, and compare URL gate.
- **Frontend (`npm.cmd test` in `frontend/`)**: **8 passed** (`App.test.jsx` covering V5 common `401` `session_expired` clearing cached state & CSRF cache without logging out on invalid login or upstream GitHub `401`, tab-focus session revalidation, clean LoginView without technical env clutter, unauthenticated auth gate, password show/hide, registration strength & mismatch checks, forgot/reset password & `verify_token` URL flows, login/logout, CSRF headers, Light/Dark mode + system preference persistence, Dashboard counts & recommended issues, Explore stale cancellation & GSoC 2027 guard, Workspace expandable sections & Compare URL approval, My Contributions pipeline + public PR lookup + PR feedback inspector, and Settings `public.radar_users` status + explicit Google/GitHub linking).
- **Frontend Production Build (`npm.cmd run build` in `frontend/`)**: Succeeded (`dist/index.html`, CSS, and JS bundles).

### Live Localhost Smoke Verification & Remaining Configuration
- **Live local servers**: FastAPI (`http://127.0.0.1:8000`) and Vite (`http://localhost:5173`) verified with `/api/health` (`session_persistence`, `email_provider`, `storage_backend`), `/api/me`, unauthenticated `401` (`X-Radar-Auth-Error: session_expired`) on protected routes, plus automated tests across mocked Supabase, Google OIDC, GitHub OAuth, and Resend HTTPS APIs.
- **Remaining live configuration**:
  1. Run [`backend/migrations/v5_sessions.sql`](backend/migrations/v5_sessions.sql) once in your live Supabase SQL Editor (`Table Editor > public.radar_users` remains unchanged; `public.radar_sessions` will persist sessions for production).
  2. Set `EMAIL_PROVIDER=resend`, `RESEND_API_KEY`, and `RESEND_FROM` in `backend/.env` / Render environment variables (plus `SESSION_ENCRYPTION_KEY` if desired) for live verification & password-reset emails.
  3. Set live `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` and `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` in `backend/.env` / Render if authenticating real OAuth flows locally or in production.

---

## Contributing and license

Radar's original source is released under the [MIT License](LICENSE). Contributions are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md) for development and AI contribution guidelines, [SECURITY.md](SECURITY.md) for private vulnerability reporting, and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for dependency licensing information.
