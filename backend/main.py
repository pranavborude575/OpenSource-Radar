import base64
import datetime
import os
import secrets
from pathlib import Path
from urllib.parse import quote, urlencode, urlparse

from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))

import httpx
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from github_api import (
    DIFFICULTY,
    LANGS,
    SORT_OPTIONS,
    TYPES,
    analyze,
    discover,
    gh,
    repo_files,
    safe_branch,
    safe_file_path,
    safe_owner,
    safe_repo,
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


def resolve_session_secret(
    key_path: Path | None = None,
    secure: bool | None = None,
    configured_secret: str | None = None,
) -> str:
    """Return configured SESSION_SECRET or atomically persist a local HTTP key."""
    is_secure = SECURE if secure is None else secure
    secret = os.getenv("SESSION_SECRET") if configured_secret is None else configured_secret
    if secret:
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
                origins.add(f"{parsed.scheme}://127.0.0.1:{parsed.port}" if parsed.port else f"{parsed.scheme}://127.0.0.1")
            elif parsed.hostname == "127.0.0.1":
                origins.add(f"{parsed.scheme}://localhost:{parsed.port}" if parsed.port else f"{parsed.scheme}://localhost")
    return sorted(origins)


ALLOWED_ORIGINS = _allowed_origins()
CROSS_SITE = SECURE and (urlparse(FRONT).netloc != urlparse(BACK).netloc)

router = APIRouter()

# Tokens are kept only in server memory; the browser session stores an opaque reference.
sessions: dict[str, dict] = {}


def identity(r: Request):
    return sessions.get(r.session.get("sid"), {})


def user(r: Request):
    if "guest" not in r.session:
        r.session["guest"] = secrets.token_hex(16)
    return identity(r).get("login") or "guest:" + r.session["guest"]


def token(r: Request):
    return identity(r).get("token")


def check_origin(r: Request):
    origin = r.headers.get("origin")
    if origin is not None and origin not in ALLOWED_ORIGINS:
        raise HTTPException(403, "Origin not allowed")


@router.get("/api/health")
def health():
    return {
        "status": "ok",
        "github_oauth": bool(os.getenv("GITHUB_CLIENT_ID") and os.getenv("GITHUB_CLIENT_SECRET")),
        "oauth_callback_url": BACK + "/api/auth/callback",
        "oauth_required_env": [
            "GITHUB_CLIENT_ID",
            "GITHUB_CLIENT_SECRET",
            "FRONTEND_URL",
            "BACKEND_URL",
        ]
        + (["SESSION_SECRET"] if SECURE else []),
        "github_token": bool(os.getenv("GITHUB_TOKEN")),
        "gemini": bool(os.getenv("GEMINI_API_KEY")),
        "supabase": using_supabase(),
        "redis": bool(os.getenv("REDIS_URL")),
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
    u = identity(r)
    return {"login": u.get("login"), "avatar": u.get("avatar"), "connected": bool(u)}


@router.get("/api/auth/github")
def login(r: Request):
    cid = os.getenv("GITHUB_CLIENT_ID")
    if not cid or not os.getenv("GITHUB_CLIENT_SECRET"):
        raise HTTPException(503, "Configure GitHub OAuth client ID and secret in backend/.env first")
    state = secrets.token_urlsafe(32)
    r.session["state"] = state
    return RedirectResponse(
        "https://github.com/login/oauth/authorize?"
        + urlencode(
            {
                "client_id": cid,
                "redirect_uri": BACK + "/api/auth/callback",
                "state": state,
                "scope": "read:user public_repo",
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
    if error:
        r.session.pop("state", None)
        return RedirectResponse(f"{FRONT}?auth_error={quote(error)}")
    if not os.getenv("GITHUB_CLIENT_ID") or not os.getenv("GITHUB_CLIENT_SECRET"):
        raise HTTPException(503, "GitHub OAuth is not configured")
    expected_state = r.session.pop("state", "")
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
    access = resp.json().get("access_token")
    if not access:
        raise HTTPException(400, "GitHub OAuth failed")
    u = await gh("/user", access, nocache=True)
    sid = secrets.token_urlsafe(32)
    sessions[sid] = {"token": access, "login": u["login"], "avatar": u["avatar_url"]}
    r.session["sid"] = sid
    return RedirectResponse(FRONT)


@router.post("/api/auth/logout")
def logout(r: Request):
    check_origin(r)
    sessions.pop(r.session.pop("sid", None), None)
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
    issue = await analyze(p.repo, p.number, token(r))
    if issue["state"] != "open" or issue["assigned"] or issue["duplicate_prs"]:
        raise HTTPException(
            409,
            "Existing assignment, closed issue or potential duplicate; choose another issue or coordinate manually",
        )
    if not issue["guidelines"]:
        raise HTTPException(409, "No CONTRIBUTING file found; review manually before using AI.")
    files = {}
    for path in p.paths[:5]:
        clean_path = safe_file_path(path)
        obj = await gh(f"/repos/{safe_repo(p.repo)}/contents/{quote(clean_path, safe='/')}", token(r))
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
    u = identity(r)
    if not u:
        return {"connected": False, "items": []}
    result = await gh(
        "/search/issues",
        u["token"],
        params={"q": f"is:pr author:{u['login']}", "sort": "updated", "per_page": 30},
    )
    items, counts = _summarize_pr_items(result.get("items", []))
    return {"connected": True, "login": u["login"], "counts": counts, "total": len(items), "items": items}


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
    async with httpx.AsyncClient(base_url="https://api.github.com", timeout=25) as client:
        p = await gh(f"/repos/{repo_full}/pulls/{number}", token(r), client=client)
        rev = await gh(f"/repos/{repo_full}/pulls/{number}/reviews", token(r), client=client)
        inline_comments = await gh(
            f"/repos/{repo_full}/pulls/{number}/comments",
            token(r),
            client=client,
            params={"per_page": 30},
        )
        issue_comments = await gh(
            f"/repos/{repo_full}/issues/{number}/comments",
            token(r),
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
    app_instance = FastAPI(title="OpenSource Radar", version="0.1.0")
    app_instance.add_middleware(
        SessionMiddleware,
        secret_key=resolve_session_secret(
            key_path=session_key_path,
            secure=is_secure,
            configured_secret=configured_secret,
        ),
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
