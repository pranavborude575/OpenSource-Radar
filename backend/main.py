import base64
import datetime
import hashlib
import os
import secrets
import time
from pathlib import Path
from urllib.parse import quote, urlencode, urlparse

from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))

import httpx
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from github_api import (
    DIFFICULTY,
    LANGS,
    SORT_OPTIONS,
    TYPES,
    analyze,
    discover,
    ensure_public_repo,
    gh,
    has_disallowed_github_scope,
    is_automated_dashboard,
    parse_oauth_scopes,
    repo_files,
    safe_branch,
    safe_file_path,
    safe_owner,
    safe_repo,
    summarize,
)
from gsoc import ORGS, UNANNOUNCED_YEARS
from store import (
    PIPELINE_STAGES,
    get_plan,
    remote as using_supabase,
    remove_saved,
    save,
    save_plan,
    saved,
    update_saved_stage,
)

FRONT = os.getenv("FRONTEND_URL", "http://localhost:5173").rstrip("/")
BACK = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
SECURE = BACK.startswith("https:")
DEFAULT_SESSION_KEY_PATH = Path(__file__).with_name(".radar-session-key")
SESSION_TTL_SECONDS = max(300, int(os.getenv("SESSION_TTL_SECONDS", "43200")))
OAUTH_TX_TTL_SECONDS = 600
OAUTH_TX_MAX_ENTRIES = 512


def resolve_session_secret(
    key_path: Path | None = None,
    secure: bool | None = None,
    configured_secret: str | None = None,
) -> str:
    """Return configured SESSION_SECRET or atomically persist a local HTTP key."""
    is_secure = SECURE if secure is None else secure
    secret = os.getenv("SESSION_SECRET") if configured_secret is None else configured_secret
    if secret and secret.strip():
        return secret
    if is_secure:
        raise RuntimeError("Configure SESSION_SECRET for production")

    target = key_path or DEFAULT_SESSION_KEY_PATH
    if target.is_symlink():
        raise RuntimeError(f"Refusing symlinked local session key path: {target.name}")
    if target.is_dir():
        raise RuntimeError(
            f"Local session key path '{target.name}' is a directory. Remove it or configure SESSION_SECRET."
        )

    candidate = secrets.token_hex(32)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        fd = os.open(target, flags, 0o600)
        try:
            os.write(fd, (candidate + "\n").encode("ascii"))
            os.fsync(fd)
        finally:
            os.close(fd)
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
        return candidate
    except FileExistsError:
        pass
    except OSError as exc:
        raise RuntimeError(
            f"Unable to initialize local session key file '{target.name}': {exc.strerror or type(exc).__name__}. "
            "Configure SESSION_SECRET or ensure the directory is writable."
        ) from exc

    if target.is_dir():
        raise RuntimeError(
            f"Local session key path '{target.name}' is a directory. Remove it or configure SESSION_SECRET."
        )
    try:
        existing = target.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise RuntimeError(
            f"Unable to read local session key file '{target.name}': {exc.strerror or type(exc).__name__}. "
            "Configure SESSION_SECRET or check file permissions."
        ) from exc

    if len(existing) < 32:
        raise RuntimeError(
            f"Local session key file '{target.name}' is empty or too short; remove it or configure SESSION_SECRET."
        )
    return existing


def _allowed_origins():
    origins = {FRONT, BACK}
    if not SECURE:
        for url in (FRONT, BACK):
            parsed = urlparse(url)
            if parsed.hostname == "localhost":
                origins.add(
                    f"{parsed.scheme}://127.0.0.1:{parsed.port}"
                    if parsed.port
                    else f"{parsed.scheme}://127.0.0.1"
                )
            elif parsed.hostname == "127.0.0.1":
                origins.add(
                    f"{parsed.scheme}://localhost:{parsed.port}"
                    if parsed.port
                    else f"{parsed.scheme}://localhost"
                )
    return sorted(origins)


ALLOWED_ORIGINS = _allowed_origins()
CROSS_SITE = SECURE and (urlparse(FRONT).netloc != urlparse(BACK).netloc)

router = APIRouter()

# Tokens and identity records are kept strictly in server memory; the HTTP-only cookie holds only an opaque sid.
sessions: dict[str, dict] = {}
# OAuth state/nonce/PKCE transactions live strictly server-side; the cookie carries only an opaque tx reference.
oauth_transactions: dict[str, dict] = {}


def _prune_oauth_transactions(now: float | None = None):
    ts = time.time() if now is None else now
    expired = [
        k for k, v in oauth_transactions.items() if (ts - v.get("created_at", 0)) > OAUTH_TX_TTL_SECONDS
    ]
    for k in expired:
        oauth_transactions.pop(k, None)
    while len(oauth_transactions) >= OAUTH_TX_MAX_ENTRIES:
        oldest = next(iter(oauth_transactions), None)
        if not oldest:
            break
        oauth_transactions.pop(oldest, None)


def _create_oauth_tx(r: Request, cookie_key: str, payload: dict) -> str:
    now = time.time()
    prev_id = r.session.pop(cookie_key, None)
    if isinstance(prev_id, str):
        oauth_transactions.pop(prev_id, None)
    _prune_oauth_transactions(now)
    tx_id = secrets.token_urlsafe(32)
    oauth_transactions[tx_id] = {**payload, "created_at": now}
    r.session[cookie_key] = tx_id
    return tx_id


def _pop_oauth_tx(r: Request, cookie_key: str) -> dict | None:
    tx_id = r.session.pop(cookie_key, None)
    if not isinstance(tx_id, str) or not tx_id:
        return None
    return oauth_transactions.pop(tx_id, None)


def _purge_sid_transactions(sid: str | None):
    if not sid:
        return
    for k in [k for k, v in oauth_transactions.items() if v.get("sid") == sid]:
        oauth_transactions.pop(k, None)


def _active_session(r: Request) -> dict:
    sid = r.session.get("sid")
    if not sid:
        return {}
    sess = sessions.get(sid)
    if not sess:
        r.session.pop("sid", None)
        r.session.pop("issued_at", None)
        return {}
    if time.time() >= sess.get("expires_at", 0):
        sessions.pop(sid, None)
        r.session.pop("sid", None)
        r.session.pop("issued_at", None)
        return {}
    return sess


def identity(r: Request) -> dict:
    return _active_session(r)


def user(r: Request) -> str:
    sess = _active_session(r)
    if sess.get("owner"):
        return sess["owner"]
    if "guest" not in r.session:
        r.session["guest"] = secrets.token_hex(16)
    return "guest:" + r.session["guest"]


def token(r: Request) -> str | None:
    gh_info = _active_session(r).get("github") or {}
    return gh_info.get("token")


def check_origin(r: Request):
    origin = r.headers.get("origin")
    if origin is not None and origin not in ALLOWED_ORIGINS:
        raise HTTPException(403, "Origin not allowed")


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _verify_google_id_token(raw_id_token: str, expected_nonce: str, client_id: str) -> dict:
    claims = google_id_token.verify_oauth2_token(
        raw_id_token,
        google_requests.Request(),
        client_id,
    )
    if claims.get("iss") not in ("https://accounts.google.com", "accounts.google.com"):
        raise ValueError("Invalid Google ID token issuer")
    if claims.get("aud") != client_id:
        raise ValueError("Invalid Google ID token audience")
    token_nonce = claims.get("nonce") or ""
    if not token_nonce or not secrets.compare_digest(token_nonce, expected_nonce):
        raise ValueError("Invalid Google ID token nonce")
    sub = claims.get("sub")
    if not sub or not isinstance(sub, str):
        raise ValueError("Missing Google subject claim")
    return claims


@router.get("/api/health")
def health():
    required_base = ["FRONTEND_URL", "BACKEND_URL"] + (["SESSION_SECRET"] if SECURE else [])
    return {
        "status": "ok",
        "google_oauth": bool(os.getenv("GOOGLE_CLIENT_ID") and os.getenv("GOOGLE_CLIENT_SECRET")),
        "google_callback_url": BACK + "/api/auth/google/callback",
        "google_origin": FRONT,
        "google_required_env": ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"] + required_base,
        "github_oauth": bool(os.getenv("GITHUB_CLIENT_ID") and os.getenv("GITHUB_CLIENT_SECRET")),
        "oauth_callback_url": BACK + "/api/auth/callback",
        "github_scope": "read:user",
        "oauth_required_env": ["GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET"] + required_base,
        "github_token": bool(os.getenv("GITHUB_TOKEN")),
        "gemini": bool(os.getenv("GEMINI_API_KEY")),
        "supabase": using_supabase(),
        "redis": bool(os.getenv("REDIS_URL")),
        "session_ttl_seconds": SESSION_TTL_SECONDS,
    }


@router.get("/api/catalog")
def catalog():
    return {
        "types": list(TYPES),
        "languages": sorted(LANGS),
        "difficulties": list(DIFFICULTY),
        "sort_options": list(SORT_OPTIONS),
        "pipeline_stages": list(PIPELINE_STAGES),
        "organizations": ORGS,
        "years": sorted({y for o in ORGS for y in o["years"]}, reverse=True),
        "gsoc_unannounced_years": UNANNOUNCED_YEARS,
        "gsoc_note": (
            "Curated subset of verified organizations (2024-2026). "
            "2027 organizations are not announced yet and are never assumed prematurely."
        ),
    }


@router.get("/api/me")
def me(r: Request):
    sess = _active_session(r)
    gh_info = sess.get("github")
    return {
        "authenticated": bool(sess),
        "provider": sess.get("provider"),
        "sub": sess.get("sub"),
        "name": sess.get("name"),
        "email": sess.get("email"),
        "email_verified": sess.get("email_verified"),
        "picture": sess.get("picture"),
        "expires_at": sess.get("expires_at"),
        "github_connected": bool(gh_info),
        "github": (
            {
                "login": gh_info.get("login"),
                "avatar": gh_info.get("avatar"),
                "name": gh_info.get("name"),
                "html_url": gh_info.get("html_url"),
                "public_repos": gh_info.get("public_repos", 0),
            }
            if gh_info
            else None
        ),
        # Compatibility fields representing GitHub link status
        "connected": bool(gh_info),
        "login": gh_info.get("login") if gh_info else None,
        "avatar": gh_info.get("avatar") if gh_info else None,
    }


@router.get("/api/auth/google")
def google_login(r: Request):
    cid = os.getenv("GOOGLE_CLIENT_ID")
    if not cid or not os.getenv("GOOGLE_CLIENT_SECRET"):
        raise HTTPException(503, "Configure GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in backend/.env first")
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = _pkce_challenge(verifier)
    _create_oauth_tx(
        r,
        "oauth_google_tx",
        {
            "provider": "google",
            "state": state,
            "nonce": nonce,
            "code_verifier": verifier,
        },
    )
    return RedirectResponse(
        "https://accounts.google.com/o/oauth2/v2/auth?"
        + urlencode(
            {
                "client_id": cid,
                "redirect_uri": BACK + "/api/auth/google/callback",
                "response_type": "code",
                "scope": "openid email profile",
                "state": state,
                "nonce": nonce,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "prompt": "select_account",
            }
        )
    )


@router.get("/api/auth/google/callback")
async def google_callback(
    r: Request,
    code: str | None = None,
    state: str = "",
    error: str | None = None,
):
    # Atomically consume server-side transaction before any error redirect or token exchange.
    tx = _pop_oauth_tx(r, "oauth_google_tx")
    if error:
        return RedirectResponse(f"{FRONT}?auth_error={quote(error)}")
    cid = os.getenv("GOOGLE_CLIENT_ID")
    csec = os.getenv("GOOGLE_CLIENT_SECRET")
    if not cid or not csec:
        raise HTTPException(503, "Google OAuth is not configured")
    if (
        not isinstance(tx, dict)
        or tx.get("provider") != "google"
        or (time.time() - tx.get("created_at", 0)) > OAUTH_TX_TTL_SECONDS
    ):
        raise HTTPException(400, "Invalid or expired Google OAuth state")
    expected_state = tx.get("state", "")
    if not state or not expected_state or not secrets.compare_digest(state, expected_state):
        raise HTTPException(400, "Invalid Google OAuth state")
    if not code:
        raise HTTPException(400, "Missing Google authorization code")

    async with httpx.AsyncClient(timeout=20) as c:
        resp = await c.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": cid,
                "client_secret": csec,
                "redirect_uri": BACK + "/api/auth/google/callback",
                "grant_type": "authorization_code",
                "code_verifier": tx.get("code_verifier", ""),
            },
            headers={"Accept": "application/json"},
        )
    if resp.status_code >= 400:
        raise HTTPException(401, "Google OAuth token exchange failed")
    raw_id_token = resp.json().get("id_token")
    if not raw_id_token:
        raise HTTPException(401, "Google response did not include an ID token")

    try:
        claims = _verify_google_id_token(raw_id_token, tx.get("nonce", ""), cid)
    except Exception as exc:
        raise HTTPException(401, "Google ID token verification failed") from exc

    # Rotate session ID on authentication; never merge guest data into Google identity.
    old_sid = r.session.pop("sid", None)
    if old_sid:
        sessions.pop(old_sid, None)
        _purge_sid_transactions(old_sid)
    old_gh_tx = r.session.pop("oauth_github_tx", None)
    if isinstance(old_gh_tx, str):
        oauth_transactions.pop(old_gh_tx, None)

    now = time.time()
    new_sid = secrets.token_urlsafe(32)
    sub = claims["sub"]
    sessions[new_sid] = {
        "provider": "google",
        "sub": sub,
        "owner": f"google:{sub}",
        "email": claims.get("email"),
        "email_verified": bool(claims.get("email_verified")),
        "name": claims.get("name") or claims.get("email") or "Google User",
        "picture": claims.get("picture"),
        "created_at": now,
        "expires_at": now + SESSION_TTL_SECONDS,
        "github": None,
    }
    r.session["sid"] = new_sid
    r.session["issued_at"] = now
    return RedirectResponse(FRONT)


@router.get("/api/auth/github")
def login(r: Request):
    sess = _active_session(r)
    current_sid = r.session.get("sid")
    if not sess or not current_sid:
        raise HTTPException(401, "Sign in with Google before linking your GitHub account")
    cid = os.getenv("GITHUB_CLIENT_ID")
    if not cid or not os.getenv("GITHUB_CLIENT_SECRET"):
        raise HTTPException(503, "Configure GitHub OAuth client ID and secret in backend/.env first")
    state = secrets.token_urlsafe(32)
    _create_oauth_tx(
        r,
        "oauth_github_tx",
        {
            "provider": "github",
            "state": state,
            "sid": current_sid,
            "owner": sess.get("owner"),
        },
    )
    return RedirectResponse(
        "https://github.com/login/oauth/authorize?"
        + urlencode(
            {
                "client_id": cid,
                "redirect_uri": BACK + "/api/auth/callback",
                "state": state,
                "scope": "read:user",
            }
        )
    )


@router.get("/api/auth/callback")
async def callback(
    r: Request,
    code: str | None = None,
    state: str = "",
    error: str | None = None,
):
    # Atomically consume transaction before exchange or redirect.
    tx = _pop_oauth_tx(r, "oauth_github_tx")
    if error:
        return RedirectResponse(f"{FRONT}?auth_error={quote(error)}")
    if not os.getenv("GITHUB_CLIENT_ID") or not os.getenv("GITHUB_CLIENT_SECRET"):
        raise HTTPException(503, "GitHub OAuth is not configured")
    sess = _active_session(r)
    current_sid = r.session.get("sid")
    if not sess or not current_sid:
        raise HTTPException(401, "Active Google session is required to link GitHub")
    if not isinstance(tx, dict) or tx.get("provider") != "github":
        raise HTTPException(400, "Invalid or already consumed GitHub OAuth state")
    if tx.get("sid") != current_sid or tx.get("owner") != sess.get("owner"):
        raise HTTPException(401, "GitHub OAuth transaction does not match active Google session")
    if (time.time() - tx.get("created_at", 0)) > OAUTH_TX_TTL_SECONDS:
        raise HTTPException(400, "Expired GitHub OAuth state")
    expected_state = tx.get("state", "")
    if not state or not expected_state or not secrets.compare_digest(state, expected_state):
        raise HTTPException(400, "Invalid OAuth state")
    if not code:
        raise HTTPException(400, "Missing OAuth authorization code")

    async with httpx.AsyncClient(timeout=20) as c:
        resp = await c.post(
            "https://github.com/login/oauth/access_token",
            json={
                "client_id": os.environ["GITHUB_CLIENT_ID"],
                "client_secret": os.environ["GITHUB_CLIENT_SECRET"],
                "code": code,
                "redirect_uri": BACK + "/api/auth/callback",
            },
            headers={"Accept": "application/json"},
        )
    token_data = resp.json()
    granted_scopes = parse_oauth_scopes(token_data.get("scope"))
    if has_disallowed_github_scope(granted_scopes):
        raise HTTPException(
            403,
            "GitHub returned an unexpectedly broad repository scope (repo/public_repo). "
            "Revoke prior app authorization in GitHub Settings -> Applications -> Authorized OAuth Apps and retry with read:user.",
        )
    access = token_data.get("access_token")
    if not access:
        raise HTTPException(400, "GitHub OAuth failed")
    u = await gh("/user", access, nocache=True)

    # Re-verify after network awaits so concurrent logout, disconnect, or link rotation cannot resurrect stale session.
    live_sess = sessions.get(current_sid)
    if (
        not live_sess
        or time.time() >= live_sess.get("expires_at", 0)
        or live_sess.get("owner") != tx.get("owner")
    ):
        raise HTTPException(
            401,
            "Google session ended, expired, or rotated while linking GitHub; sign in and retry.",
        )

    sessions.pop(current_sid, None)
    _purge_sid_transactions(current_sid)
    new_sid = secrets.token_urlsafe(32)
    updated_sess = dict(live_sess)
    updated_sess["expires_at"] = time.time() + SESSION_TTL_SECONDS
    updated_sess["github"] = {
        "token": access,
        "login": u["login"],
        "avatar": u.get("avatar_url"),
        "name": u.get("name"),
        "html_url": u.get("html_url"),
        "public_repos": u.get("public_repos", 0),
        "followers": u.get("followers", 0),
    }
    sessions[new_sid] = updated_sess
    r.session["sid"] = new_sid
    return RedirectResponse(FRONT)


@router.post("/api/auth/github/disconnect")
def disconnect_github(r: Request):
    check_origin(r)
    sess = _active_session(r)
    if not sess:
        raise HTTPException(401, "Sign in with Google first")
    old_sid = r.session.get("sid")
    sessions.pop(old_sid, None)
    _purge_sid_transactions(old_sid)
    old_gh_tx = r.session.pop("oauth_github_tx", None)
    if isinstance(old_gh_tx, str):
        oauth_transactions.pop(old_gh_tx, None)
    new_sid = secrets.token_urlsafe(32)
    updated = dict(sess)
    updated["github"] = None
    sessions[new_sid] = updated
    r.session["sid"] = new_sid
    return {
        "ok": True,
        "github_connected": False,
        "note": "Server session token cleared. To revoke GitHub OAuth app consent permanently, remove OpenSource Radar in GitHub Settings -> Applications -> Authorized OAuth Apps.",
    }


@router.post("/api/auth/logout")
def logout(r: Request):
    check_origin(r)
    old_sid = r.session.pop("sid", None)
    sessions.pop(old_sid, None)
    _purge_sid_transactions(old_sid)
    for tx_key in ("oauth_google_tx", "oauth_github_tx"):
        old_tx = r.session.pop(tx_key, None)
        if isinstance(old_tx, str):
            oauth_transactions.pop(old_tx, None)
    r.session.pop("issued_at", None)
    r.session.pop("guest", None)
    return {"ok": True}


@router.get("/api/discover")
async def search(
    r: Request,
    kind: str = "All",
    language: str = "All",
    difficulty: str = "All",
    mode: str = "general",
    year: int = 2026,
    q: str = "",
    sort_by: str = "score",
    hide_stale: bool = False,
    hide_risky: bool = False,
):
    return await discover(
        kind,
        language,
        difficulty,
        mode,
        year,
        q,
        token(r),
        sort_by=sort_by,
        hide_stale=hide_stale,
        hide_risky=hide_risky,
    )


@router.get("/api/analyze/{owner}/{repo}/{number}")
async def details(r: Request, owner: str, repo: str, number: int):
    return await analyze(owner + "/" + repo, number, token(r))


@router.get("/api/files/{owner}/{repo}")
async def list_files(r: Request, owner: str, repo: str, branch: str = "", q: str = ""):
    return await repo_files(owner + "/" + repo, branch=branch or None, query=q, token=token(r))


@router.get("/api/saved")
def list_saved(r: Request):
    return saved(user(r))


@router.post("/api/saved")
def mark(r: Request, issue: dict):
    check_origin(r)
    if not all(k in issue for k in ("id", "repo", "number", "title", "url")):
        raise HTTPException(400, "Invalid issue")
    safe_repo(issue["repo"])
    return save(user(r), issue)


@router.delete("/api/saved/{issue_id}")
def unmark(r: Request, issue_id: str):
    check_origin(r)
    if not issue_id or len(issue_id) > 64:
        raise HTTPException(400, "Invalid issue id")
    return remove_saved(user(r), issue_id)


class StageUpdate(BaseModel):
    stage: str


@router.patch("/api/saved/{issue_id}/stage")
def set_saved_stage(r: Request, issue_id: str, payload: StageUpdate):
    check_origin(r)
    if not issue_id or len(issue_id) > 64:
        raise HTTPException(400, "Invalid issue id")
    if payload.stage not in PIPELINE_STAGES:
        raise HTTPException(400, "Invalid pipeline stage")
    updated = update_saved_stage(user(r), issue_id, payload.stage)
    if not updated:
        raise HTTPException(404, "Saved issue not found")
    return updated


class PlanRequest(BaseModel):
    repo: str
    number: int
    paths: list[str] = []
    policy_reviewed: bool = False
    include_draft_patch: bool = False


@router.post("/api/plan")
async def plan(r: Request, p: PlanRequest):
    check_origin(r)
    if not p.policy_reviewed:
        raise HTTPException(400, "Review repository policy and duplicate risks before assisted planning")
    repo_full = safe_repo(p.repo)
    if p.number < 1:
        raise HTTPException(400, "Invalid issue number")
    clean_paths = [safe_file_path(path) for path in p.paths[:5]]
    req_tok = token(r)
    # Fail closed on non-public repositories before analyze, file reads, or Gemini planning.
    await ensure_public_repo(repo_full, req_tok, gh_fn=gh)
    issue = await analyze(repo_full, p.number, req_tok)
    if issue["state"] != "open" or issue["assigned"] or issue["duplicate_prs"]:
        raise HTTPException(
            409,
            "Existing assignment, closed issue or potential duplicate; choose another issue or coordinate manually",
        )
    has_contributing = issue.get("primary_contributing_found", bool(issue.get("guidelines")))
    if not has_contributing:
        raise HTTPException(
            409,
            "No dedicated CONTRIBUTING file found; review manually before using AI.",
        )
    files = {}
    for clean_path in clean_paths:
        obj = await gh(f"/repos/{repo_full}/contents/{quote(clean_path, safe='/')}", req_tok)
        if isinstance(obj, dict) and obj.get("type") == "file" and obj.get("size", 0) < 100000 and obj.get("content"):
            files[clean_path] = base64.b64decode(obj["content"]).decode("utf8", errors="replace")[:8000]
    from agent import prepare

    return prepare(issue, files, include_draft_patch=p.include_draft_patch)


class SavedPlanPayload(BaseModel):
    mode: str = "manual"
    stage: str = "planned"
    stage_updated_at: str = Field(default="", max_length=64)
    plan_text: str = Field(default="", max_length=32000)
    test_plan: str = Field(default="", max_length=8000)
    risk_notes: str = Field(default="", max_length=8000)
    draft_patch: str = Field(default="", max_length=16000)
    target_paths: list[str] = Field(default_factory=list, max_length=10)
    pr_title: str = Field(default="", max_length=200)
    pr_body: str = Field(default="", max_length=12000)
    fork_owner: str = Field(default="", max_length=60)
    branch: str = Field(default="", max_length=120)
    readiness: dict[str, bool] = Field(default_factory=dict)
    readiness_evidence: dict[str, dict[str, str]] = Field(default_factory=dict)


@router.get("/api/plans/{owner}/{repo}/{number}")
def load_saved_plan(r: Request, owner: str, repo: str, number: int):
    full_repo = safe_repo(owner + "/" + repo)
    data = get_plan(user(r), full_repo, number)
    return {"found": bool(data), "plan": data}


@router.post("/api/plans/{owner}/{repo}/{number}")
def store_saved_plan(r: Request, owner: str, repo: str, number: int, payload: SavedPlanPayload):
    check_origin(r)
    full_repo = safe_repo(owner + "/" + repo)
    if number < 1:
        raise HTTPException(400, "Invalid issue number")
    if payload.stage not in PIPELINE_STAGES:
        raise HTTPException(400, "Invalid pipeline stage")
    for p_item in payload.target_paths:
        safe_file_path(p_item)
    return save_plan(user(r), full_repo, number, payload.model_dump())


def _summarize_pr_items(raw_items):
    items = []
    counts = {"open": 0, "merged": 0, "closed": 0}
    for p in raw_items:
        state = (
            "open"
            if p["state"] == "open"
            else ("merged" if (p.get("pull_request") or {}).get("merged_at") else "closed")
        )
        counts[state] += 1
        items.append(
            {
                "title": p["title"],
                "url": p["html_url"],
                "repo": p["repository_url"].split("/repos/")[-1],
                "state": state,
                "draft": bool(p.get("draft")),
                "number": p["number"],
                "updated": p["updated_at"],
            }
        )
    return items, counts


@router.get("/api/contributions")
async def contributions(r: Request):
    sess = _active_session(r)
    gh_info = sess.get("github") if sess else None
    if not sess or not gh_info:
        return {"connected": False, "google_authenticated": bool(sess), "items": []}
    result = await gh(
        "/search/issues",
        gh_info["token"],
        nocache=True,
        params={"q": f"is:pr is:public author:{gh_info['login']}", "sort": "updated", "per_page": 30},
    )
    items, counts = _summarize_pr_items(result.get("items", []))
    return {"connected": True, "login": gh_info["login"], "counts": counts, "total": len(items), "items": items}


@router.get("/api/github/overview")
async def github_overview(r: Request):
    sess = _active_session(r)
    if not sess:
        raise HTTPException(401, "Sign in with Google to view your authenticated GitHub overview.")
    gh_info = sess.get("github")
    if not gh_info:
        return {
            "google_authenticated": True,
            "github_connected": False,
            "profile": None,
            "repos": [],
            "prs": [],
            "counts": {"open": 0, "merged": 0, "closed": 0},
            "opportunities": [],
            "opportunities_note": "",
        }

    gh_token = gh_info["token"]
    login = gh_info["login"]

    async with httpx.AsyncClient(base_url="https://api.github.com", timeout=25) as client:
        profile_raw = await gh("/user", gh_token, client=client, nocache=True)
        verified_login = profile_raw.get("login") or login
        repos_raw = await gh(
            f"/users/{quote(verified_login, safe='')}/repos",
            gh_token,
            client=client,
            nocache=True,
            params={"type": "owner", "sort": "updated", "per_page": 12},
        )
        prs_raw = await gh(
            "/search/issues",
            gh_token,
            client=client,
            nocache=True,
            params={"q": f"is:pr is:public author:{verified_login}", "sort": "updated", "per_page": 20},
        )

        public_repos = [
            {
                "full_name": repo_obj["full_name"],
                "name": repo_obj["name"],
                "html_url": repo_obj["html_url"],
                "description": repo_obj.get("description") or "",
                "language": repo_obj.get("language"),
                "stars": repo_obj.get("stargazers_count", 0),
                "open_issues": repo_obj.get("open_issues_count", 0),
                "updated": repo_obj.get("updated_at"),
                "fork": bool(repo_obj.get("fork")),
            }
            for repo_obj in (repos_raw if isinstance(repos_raw, list) else [])
            if repo_obj.get("private") is False and repo_obj.get("visibility") == "public"
        ]

        # Derive top allowlisted languages from user's public repos for explainable opportunity suggestions
        lang_counts: dict[str, int] = {}
        for rp in public_repos:
            lang = rp.get("language")
            if lang in LANGS:
                lang_counts[lang] = lang_counts.get(lang, 0) + 1
        top_langs = [k for k, _ in sorted(lang_counts.items(), key=lambda kv: kv[1], reverse=True)[:2]]

        opportunities = []
        opp_note = ""
        try:
            q_parts = ["is:issue", "is:open", "no:assignee", "is:public", "archived:false", 'label:"good first issue"']
            for lang in top_langs:
                q_parts.append(f'language:"{lang}"')
            opp_raw = await gh(
                "/search/issues",
                gh_token,
                client=client,
                nocache=True,
                params={"q": " ".join(q_parts), "sort": "updated", "order": "desc", "per_page": 15},
            )
            for item in opp_raw.get("items", []):
                if is_automated_dashboard(item):
                    continue
                opportunities.append(summarize(item, 2026))
            opportunities.sort(key=lambda x: x["score"], reverse=True)
            opp_note = (
                f"Filtered for {', '.join(top_langs)} based on your public repositories. "
                "Initial heuristics require deep issue analysis before coding."
                if top_langs
                else "Showing recent public good-first-issue candidates; run deep analysis before coding."
            )
        except HTTPException as exc:
            if exc.status_code == 429:
                opp_note = "Opportunity search hit GitHub Search rate limits; profile, repos, and PR history loaded."
            else:
                raise

    pr_items, pr_counts = _summarize_pr_items(prs_raw.get("items", []))
    return {
        "google_authenticated": True,
        "github_connected": True,
        "profile": {
            "login": verified_login,
            "name": profile_raw.get("name") or verified_login,
            "avatar": profile_raw.get("avatar_url"),
            "html_url": profile_raw.get("html_url"),
            "bio": profile_raw.get("bio") or "",
            "public_repos": profile_raw.get("public_repos", len(public_repos)),
            "followers": profile_raw.get("followers", 0),
        },
        "languages": top_langs,
        "repos": public_repos,
        "prs": pr_items,
        "counts": pr_counts,
        "opportunities": opportunities[:8],
        "opportunities_note": opp_note,
    }


@router.get("/api/contributions/public")
async def public_contributions(r: Request, username: str):
    clean_user = safe_owner(username.strip())
    try:
        result = await gh(
            "/search/issues",
            token(r),
            params={"q": f"is:pr is:public author:{clean_user}", "sort": "updated", "order": "desc", "per_page": 30},
        )
    except HTTPException as exc:
        if exc.status_code == 422:
            raise HTTPException(
                404,
                f"GitHub user '@{clean_user}' could not be searched or does not have searchable public PRs.",
            ) from exc
        raise
    items, counts = _summarize_pr_items(result.get("items", []))
    return {
        "mode": "public_lookup",
        "authenticated": False,
        "username": clean_user,
        "note": (
            f"Read-only public GitHub PR search for @{clean_user}. "
            "Does not authenticate or verify account ownership."
        ),
        "counts": counts,
        "total": len(items),
        "items": items,
    }


@router.get("/api/reviews/{owner}/{repo}/{number}")
async def reviews(r: Request, owner: str, repo: str, number: int):
    repo_full = safe_repo(owner + "/" + repo)
    if number < 1:
        raise HTTPException(400, "Invalid pull request number")
    req_tok = token(r)
    async with httpx.AsyncClient(base_url="https://api.github.com", timeout=25) as client:
        # Guard repository visibility freshly before reading PRs, reviews, or comments.
        await ensure_public_repo(repo_full, req_tok, client=client, gh_fn=gh)
        p = await gh(f"/repos/{repo_full}/pulls/{number}", req_tok, client=client)
        rev = await gh(f"/repos/{repo_full}/pulls/{number}/reviews", req_tok, client=client)
        inline_comments = await gh(
            f"/repos/{repo_full}/pulls/{number}/comments",
            req_tok,
            client=client,
            params={"per_page": 30},
        )
        issue_comments = await gh(
            f"/repos/{repo_full}/issues/{number}/comments",
            req_tok,
            client=client,
            params={"per_page": 30},
        )
    return {
        "repo": repo_full,
        "number": number,
        "title": p.get("title"),
        "url": p.get("html_url"),
        "author": (p.get("user") or {}).get("login") or "ghost",
        "draft": bool(p.get("draft")),
        "updated": p.get("updated_at"),
        "additions": p.get("additions", 0),
        "deletions": p.get("deletions", 0),
        "changed_files": p.get("changed_files", 0),
        "state": "merged" if p.get("merged") else p["state"],
        "reviews": [
            {
                "author": (x.get("user") or {}).get("login") or "ghost",
                "state": x["state"],
                "body": x.get("body") or "",
                "submitted_at": x.get("submitted_at"),
                "url": x["html_url"],
            }
            for x in (rev if isinstance(rev, list) else [])
        ],
        "review_comments": [
            {
                "author": (c.get("user") or {}).get("login") or "ghost",
                "path": c.get("path"),
                "line": c.get("line") or c.get("original_line"),
                "body": (c.get("body") or "")[:1500],
                "url": c["html_url"],
            }
            for c in (inline_comments if isinstance(inline_comments, list) else [])
        ],
        "issue_comments": [
            {
                "author": (c.get("user") or {}).get("login") or "ghost",
                "body": (c.get("body") or "")[:1500],
                "url": c["html_url"],
            }
            for c in (issue_comments if isinstance(issue_comments, list) else [])
        ],
    }


class Readiness(BaseModel):
    policy: bool = False
    duplicate_checked: bool = False
    tests: bool = False
    lint: bool = False
    diff_reviewed: bool = False
    focused: bool = False
    evidence: dict[str, dict[str, str]] = Field(default_factory=dict)


@router.post("/api/readiness")
def readiness(x: Readiness):
    weights = {
        "policy": 20,
        "duplicate_checked": 20,
        "tests": 20,
        "lint": 10,
        "diff_reviewed": 20,
        "focused": 10,
    }
    values = x.model_dump(exclude={"evidence"})
    score = sum(w for k, w in weights.items() if values[k])
    evidence_count = sum(
        1
        for k, checked in values.items()
        if checked and (x.evidence.get(k) or {}).get("note", "").strip()
    )
    return {
        "score": score,
        "ready": score == 100,
        "basis": "Self-reported checklist with contributor evidence notes, not independently verified tests.",
        "missing": [k for k, v in values.items() if not v],
        "evidence_count": evidence_count,
        "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }


class CompareUrlRequest(BaseModel):
    repo: str
    default_branch: str = "main"
    fork_owner: str
    branch: str
    title: str = ""
    body: str = ""
    readiness: Readiness
    explicit_approval: bool = False


@router.post("/api/compare-url")
def build_compare_url(r: Request, req: CompareUrlRequest):
    check_origin(r)
    repo = safe_repo(req.repo)
    repo_owner = repo.split("/")[0]
    default_branch = safe_branch(req.default_branch)
    fork_owner = safe_owner(req.fork_owner.strip())
    branch = safe_branch(req.branch.strip())

    check = readiness(req.readiness)
    if not check["ready"]:
        raise HTTPException(
            400,
            "Complete all readiness checklist items before generating the GitHub compare URL. Missing: "
            + ", ".join(check["missing"]),
        )
    if not req.explicit_approval:
        raise HTTPException(
            400,
            "Explicit human review and approval confirmation is required before opening GitHub Compare.",
        )

    head_ref = branch if fork_owner.lower() == repo_owner.lower() else f"{fork_owner}:{branch}"
    base_url = f"https://github.com/{repo}/compare/{quote(default_branch, safe='/')}...{quote(head_ref, safe='/:')}"
    query_params = {"expand": "1"}
    if req.title.strip():
        query_params["title"] = req.title.strip()[:160]
    if req.body.strip():
        query_params["body"] = req.body.strip()[:1200]
    compare_url = f"{base_url}?{urlencode(query_params)}"

    return {
        "compare_url": compare_url,
        "repo": repo,
        "base": default_branch,
        "head": head_ref,
        "auto_submitted": False,
        "requires_human_action": True,
        "notice": "OpenSource Radar never submits PRs or contacts maintainers automatically. Review your diff on GitHub and click Create pull request manually.",
    }


def create_app(
    session_key_path: Path | None = None,
    secure: bool | None = None,
    configured_secret: str | None = None,
) -> FastAPI:
    """Create a FastAPI application wired with persistent local or configured session signing."""
    is_secure = SECURE if secure is None else secure
    app_instance = FastAPI(title="OpenSource Radar", version="0.2.0")
    app_instance.add_middleware(
        SessionMiddleware,
        secret_key=resolve_session_secret(
            key_path=session_key_path,
            secure=is_secure,
            configured_secret=configured_secret,
        ),
        max_age=SESSION_TTL_SECONDS,
        https_only=is_secure,
        same_site="none" if CROSS_SITE else "lax",
    )
    app_instance.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type"],
    )
    app_instance.include_router(router)
    return app_instance


app = create_app()
