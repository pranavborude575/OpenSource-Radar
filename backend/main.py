import base64
import datetime
import hashlib
import os
import re
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import quote, urlencode, urlparse

from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))

import httpx
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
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
    consume_auth_token,
    create_auth_token,
    create_email_user,
    create_google_user,
    create_server_session,
    get_plan,
    get_server_session,
    get_user_by_email,
    get_user_by_google_sub,
    get_user_by_id,
    link_google_to_user,
    mark_user_email_verified,
    normalize_email,
    remote as using_supabase,
    remove_saved,
    revoke_all_user_sessions,
    revoke_server_session,
    save,
    save_plan,
    saved,
    update_google_profile_fields,
    update_saved_stage,
    update_user_password,
)

FRONT = os.getenv("FRONTEND_URL", "http://localhost:5173").rstrip("/")
BACK = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
SECURE = BACK.startswith("https:")
DEFAULT_SESSION_KEY_PATH = Path(__file__).with_name(".radar-session-key")
SESSION_TTL_SECONDS = max(300, int(os.getenv("SESSION_TTL_SECONDS", "43200")))
OAUTH_TX_TTL_SECONDS = 600
OAUTH_TX_MAX_ENTRIES = 512
VERIFY_TOKEN_TTL_SECONDS = 86400
RESET_TOKEN_TTL_SECONDS = 1800

PASSWORD_HASHER = PasswordHasher()
_DUMMY_PASSWORD_HASH = PASSWORD_HASHER.hash("Dummy-Constant-Timing-Check-9!")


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

# OAuth state/nonce/PKCE transactions live strictly server-side; the cookie carries only an opaque tx reference.
oauth_transactions: dict[str, dict] = {}


def build_token_cipher(session_secret: str, explicit_enc_key: str | None = None) -> Fernet:
    """Derive a domain-separated Fernet AEAD cipher for encrypting server-side OAuth tokens at rest."""
    enc_raw = (
        explicit_enc_key
        if explicit_enc_key is not None
        else (os.getenv("SESSION_ENCRYPTION_KEY") or "")
    ).strip()
    material = enc_raw.encode("utf-8") if enc_raw else session_secret.encode("utf-8")
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"opensource-radar-session-token-v1",
        info=b"github-oauth-access-token",
    )
    key = base64.urlsafe_b64encode(hkdf.derive(material))
    return Fernet(key)


def _encrypt_secret(cipher: Fernet, raw: str) -> str:
    return "v1:" + cipher.encrypt(raw.encode("utf-8")).decode("ascii")


def _decrypt_secret(cipher: Fernet, enc: str | None) -> str | None:
    if not enc or not isinstance(enc, str) or not enc.startswith("v1:"):
        return None
    try:
        return cipher.decrypt(enc[3:].encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return None


def _request_cipher(r: Request) -> Fernet:
    cipher = getattr(r.app.state, "token_cipher", None)
    if cipher is not None:
        return cipher
    return build_token_cipher(resolve_session_secret())


class SlidingWindowLimiter:
    def __init__(self, max_keys: int = 2048):
        self._buckets: dict[str, list[float]] = {}
        self._max_keys = max_keys

    def clear(self):
        self._buckets.clear()

    def check(self, key: str, limit: int, window_seconds: int):
        now = time.monotonic()
        cutoff = now - window_seconds
        if len(self._buckets) >= self._max_keys:
            self._buckets.clear()
        events = [ts for ts in self._buckets.get(key, []) if ts > cutoff]
        if len(events) >= limit:
            retry_after = max(1, int(window_seconds - (now - events[0])))
            self._buckets[key] = events
            raise HTTPException(
                429,
                f"Too many authentication attempts. Try again in {retry_after} seconds.",
                headers={"Retry-After": str(retry_after)},
            )
        events.append(now)
        self._buckets[key] = events


auth_limiter = SlidingWindowLimiter()


def _client_ip(r: Request) -> str:
    return (r.client.host if r.client else None) or "unknown"


def _rate_limit(r: Request, bucket: str, limit: int, window_seconds: int, suffix: str = ""):
    ip = _client_ip(r)
    auth_limiter.check(f"{bucket}:ip:{ip}", limit * 2, window_seconds)
    if suffix:
        auth_limiter.check(f"{bucket}:key:{ip}:{suffix}", limit, window_seconds)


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


def _revoke_user_sessions(user_id: str | None):
    if not user_id:
        return
    revoke_all_user_sessions(user_id)
    for k in [k for k, v in oauth_transactions.items() if v.get("user_id") == user_id]:
        oauth_transactions.pop(k, None)


def _hydrate_session(db_sess: dict, cipher: Fernet) -> dict | None:
    user_rec = get_user_by_id(db_sess["user_id"])
    if not user_rec:
        return None
    gh_info = None
    if db_sess.get("github_connected") and db_sess.get("github_token_enc"):
        decrypted_tok = _decrypt_secret(cipher, db_sess["github_token_enc"])
        if decrypted_tok:
            meta = dict(db_sess.get("github_data") or {})
            gh_info = {**meta, "token": decrypted_tok}
    return {
        "provider": db_sess["provider"],
        "user_id": user_rec["id"],
        "sub": user_rec.get("google_sub"),
        "owner": user_rec["storage_owner"],
        "email": user_rec.get("email"),
        "email_verified": bool(user_rec.get("email_verified")),
        "name": user_rec.get("full_name") or user_rec.get("email") or "Radar User",
        "picture": user_rec.get("picture"),
        "google_linked": bool(user_rec.get("google_sub")),
        "has_password": bool(user_rec.get("password_hash")),
        "expires_at": db_sess["expires_at"],
        "github": gh_info,
    }


def _active_session(r: Request) -> dict:
    sid = r.session.get("sid")
    if not sid or not isinstance(sid, str):
        return {}
    db_sess = get_server_session(sid)
    if not db_sess:
        r.session.pop("sid", None)
        r.session.pop("issued_at", None)
        return {}
    hydrated = _hydrate_session(db_sess, _request_cipher(r))
    if not hydrated:
        revoke_server_session(sid)
        r.session.pop("sid", None)
        r.session.pop("issued_at", None)
        return {}
    return hydrated


def require_session(r: Request) -> dict:
    sess = _active_session(r)
    if not sess or not sess.get("owner"):
        raise HTTPException(
            401,
            "Your session expired or ended. Please sign in again.",
            headers={"X-Radar-Auth-Error": "session_expired"},
        )
    return sess


def identity(r: Request) -> dict:
    return _active_session(r)


def user(r: Request) -> str:
    return require_session(r)["owner"]


def token(r: Request) -> str | None:
    gh_info = _active_session(r).get("github") or {}
    return gh_info.get("token")


def _ensure_csrf(r: Request) -> str:
    tok = r.session.get("csrf")
    if not isinstance(tok, str) or len(tok) < 20:
        tok = secrets.token_urlsafe(32)
        r.session["csrf"] = tok
    return tok


def check_origin(r: Request):
    origin = r.headers.get("origin")
    if origin is not None:
        if origin not in ALLOWED_ORIGINS:
            raise HTTPException(403, "Origin not allowed")
        return
    referer = r.headers.get("referer")
    if referer:
        parsed = urlparse(referer)
        ref_origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""
        if ref_origin and ref_origin not in ALLOWED_ORIGINS:
            raise HTTPException(403, "Origin not allowed")


def verify_csrf(r: Request):
    check_origin(r)
    expected = r.session.get("csrf")
    provided = r.headers.get("x-csrf-token")
    if not isinstance(expected, str) or not expected or not isinstance(provided, str) or not provided:
        raise HTTPException(403, "Missing or invalid CSRF token. Reload the page and retry.")
    if not secrets.compare_digest(provided, expected):
        raise HTTPException(403, "Invalid CSRF token. Reload the page and retry.")


def validate_email_address(raw: str) -> str:
    norm = normalize_email(raw)
    if (
        not norm
        or len(norm) > 254
        or any(ord(ch) < 32 for ch in norm)
        or not re.fullmatch(r"[^@\s<>()\[\],;:\\\"]+@[^@\s<>()\[\],;:\\\"]+\.[^@\s<>()\[\],;:\\\"]+", norm)
    ):
        raise HTTPException(400, "Enter a valid email address.")
    return norm


def validate_full_name(raw: str) -> str:
    cleaned = " ".join((raw or "").strip().split())
    if len(cleaned) < 2 or len(cleaned) > 80 or any(ord(ch) < 32 for ch in cleaned):
        raise HTTPException(400, "Full name must be between 2 and 80 characters.")
    return cleaned


def validate_password_strength(password: str, email: str = "") -> str:
    if not isinstance(password, str) or len(password) < 8 or len(password) > 128:
        raise HTTPException(400, "Password must be between 8 and 128 characters.")
    if len(password.encode("utf-8")) > 1024:
        raise HTTPException(400, "Password exceeds maximum length.")
    if any(ord(ch) < 32 for ch in password):
        raise HTTPException(400, "Password contains invalid control characters.")
    if not re.search(r"[a-z]", password) or not re.search(r"[A-Z]", password) or not re.search(r"\d", password):
        raise HTTPException(
            400,
            "Password must include at least one uppercase letter, one lowercase letter, and one number.",
        )
    if email and normalize_email(password) == normalize_email(email):
        raise HTTPException(400, "Password cannot be identical to your email address.")
    return password


def verify_password(password_hash: str | None, candidate: str) -> bool:
    if not password_hash:
        try:
            PASSWORD_HASHER.verify(_DUMMY_PASSWORD_HASH, candidate or "")
        except (VerifyMismatchError, InvalidHashError):
            pass
        return False
    try:
        return bool(PASSWORD_HASHER.verify(password_hash, candidate))
    except (VerifyMismatchError, InvalidHashError):
        return False


def active_email_provider() -> str | None:
    """Return active email provider ('resend' or 'smtp') only when all prerequisites are present."""
    configured = (os.getenv("EMAIL_PROVIDER") or "").strip().lower()
    resend_ready = bool(
        (os.getenv("RESEND_API_KEY") or "").strip() and (os.getenv("RESEND_FROM") or "").strip()
    )
    smtp_ready = bool(
        (os.getenv("SMTP_HOST") or "").strip() and (os.getenv("SMTP_FROM") or "").strip()
    )
    if configured == "resend":
        return "resend" if resend_ready else None
    if configured == "smtp":
        return "smtp" if smtp_ready else None
    if configured:
        return None
    if resend_ready:
        return "resend"
    if smtp_ready:
        return "smtp"
    return None


def is_email_delivery_configured() -> bool:
    return active_email_provider() is not None


def is_smtp_configured() -> bool:
    return is_email_delivery_configured()


def _send_via_resend(to_email: str, subject: str, body: str) -> bool:
    api_key = (os.getenv("RESEND_API_KEY") or "").strip()
    sender = (os.getenv("RESEND_FROM") or "").strip()
    if not api_key or not sender or any(ord(ch) < 32 for ch in sender + to_email + subject):
        raise RuntimeError("Resend configuration incomplete")
    with httpx.Client(timeout=15) as client:
        resp = client.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "from": sender,
                "to": [to_email],
                "subject": subject,
                "text": body,
            },
        )
    if resp.status_code >= 400:
        raise RuntimeError(f"Resend delivery failed ({resp.status_code})")
    return True


def _send_via_smtp(to_email: str, subject: str, body: str) -> bool:
    host = (os.getenv("SMTP_HOST") or "").strip()
    sender = (os.getenv("SMTP_FROM") or "").strip()
    if not host or not sender:
        return False
    port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = (os.getenv("SMTP_USER") or "").strip()
    smtp_password = os.getenv("SMTP_PASSWORD") or ""
    use_ssl = os.getenv("SMTP_USE_SSL", "").lower() in ("1", "true", "yes")
    use_tls = os.getenv("SMTP_USE_TLS", "true").lower() in ("1", "true", "yes")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(body)

    context = ssl.create_default_context()
    if use_ssl or port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=15, context=context) as server:
            if smtp_user:
                server.login(smtp_user, smtp_password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=15) as server:
            server.ehlo()
            if use_tls:
                server.starttls(context=context)
                server.ehlo()
            if smtp_user:
                server.login(smtp_user, smtp_password)
            server.send_message(msg)
    return True


def send_auth_email(to_email: str, subject: str, body: str) -> bool:
    provider = active_email_provider()
    if provider == "resend":
        return _send_via_resend(to_email, subject, body)
    if provider == "smtp":
        return _send_via_smtp(to_email, subject, body)
    return False


def _sanitize_github_meta(github: dict | None) -> dict | None:
    if not github or not isinstance(github, dict):
        return None
    return {
        "login": github.get("login"),
        "avatar": github.get("avatar"),
        "name": github.get("name"),
        "html_url": github.get("html_url"),
        "public_repos": github.get("public_repos", 0),
        "followers": github.get("followers", 0),
    }


def _create_user_session(r: Request, user_rec: dict, provider: str, github: dict | None = None) -> dict:
    old_sid = r.session.pop("sid", None)
    if isinstance(old_sid, str) and old_sid:
        revoke_server_session(old_sid)
        _purge_sid_transactions(old_sid)
    old_gh_tx = r.session.pop("oauth_github_tx", None)
    if isinstance(old_gh_tx, str):
        oauth_transactions.pop(old_gh_tx, None)

    cipher = _request_cipher(r)
    gh_tok = github.get("token") if isinstance(github, dict) else None
    gh_meta = _sanitize_github_meta(github) if gh_tok else None
    gh_enc = _encrypt_secret(cipher, gh_tok) if gh_tok else None

    new_sid, db_sess = create_server_session(
        user_rec["id"],
        user_rec["storage_owner"],
        provider,
        SESSION_TTL_SECONDS,
        github_data=gh_meta,
        github_token_enc=gh_enc,
    )
    r.session["sid"] = new_sid
    r.session["issued_at"] = time.time()
    _ensure_csrf(r)
    return _hydrate_session(db_sess, cipher) or {}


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
    email_prov = active_email_provider()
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
        "email_delivery": bool(email_prov),
        "email_provider": email_prov,
        "email_required_env": [
            "EMAIL_PROVIDER",
            "RESEND_API_KEY",
            "RESEND_FROM",
            "SMTP_HOST",
            "SMTP_PORT",
            "SMTP_USER",
            "SMTP_PASSWORD",
            "SMTP_FROM",
        ],
        "session_persistence": "supabase" if using_supabase() else "sqlite",
        "storage_backend": "supabase" if using_supabase() else "sqlite",
        "github_token": bool(os.getenv("GITHUB_TOKEN")),
        "gemini": bool(os.getenv("GEMINI_API_KEY")),
        "supabase": using_supabase(),
        "redis": bool(os.getenv("REDIS_URL")),
        "session_ttl_seconds": SESSION_TTL_SECONDS,
    }


@router.get("/api/catalog")
def catalog(r: Request):
    require_session(r)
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
    csrf_tok = _ensure_csrf(r)
    sess = _active_session(r)
    gh_info = sess.get("github")
    return {
        "authenticated": bool(sess),
        "csrf_token": csrf_tok,
        "provider": sess.get("provider"),
        "user_id": sess.get("user_id"),
        "sub": sess.get("sub"),
        "name": sess.get("name"),
        "email": sess.get("email"),
        "email_verified": sess.get("email_verified"),
        "picture": sess.get("picture"),
        "google_linked": bool(sess.get("google_linked")),
        "has_password": bool(sess.get("has_password")),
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


class RegisterPayload(BaseModel):
    full_name: str
    email: str
    password: str
    confirm_password: str


@router.post("/api/auth/register")
def register_account(r: Request, payload: RegisterPayload):
    verify_csrf(r)
    _rate_limit(r, "register", 8, 600)
    full_name = validate_full_name(payload.full_name)
    email = validate_email_address(payload.email)
    if payload.password != payload.confirm_password:
        raise HTTPException(400, "Passwords do not match.")
    validate_password_strength(payload.password, email)

    if get_user_by_email(email):
        raise HTTPException(
            409,
            "An account with this email already exists. Sign in or use Forgot Password.",
        )

    pw_hash = PASSWORD_HASHER.hash(payload.password)
    created = create_email_user(full_name, email, pw_hash)
    if not created:
        raise HTTPException(409, "An account with this email already exists.")

    verify_token = create_auth_token(created["id"], "verify_email", VERIFY_TOKEN_TTL_SECONDS)
    if is_email_delivery_configured():
        verify_link = f"{FRONT}?verify_token={quote(verify_token)}"
        sent_ok = False
        try:
            sent_ok = bool(
                send_auth_email(
                    email,
                    "Verify your OpenSource Radar email address",
                    (
                        f"Hello {created['full_name']},\n\n"
                        "Confirm your email address to activate your OpenSource Radar account:\n"
                        f"{verify_link}\n\n"
                        "This single-use link expires in 24 hours. If you did not register, ignore this message.\n"
                    ),
                )
            )
        except (RuntimeError, OSError, httpx.HTTPError):
            sent_ok = False

        if sent_ok:
            return {
                "ok": True,
                "email_verification_required": True,
                "email_sent": True,
                "email_delivery": True,
                "message": "Account created. Check your inbox for the verification link before signing in.",
            }
        return {
            "ok": True,
            "email_verification_required": True,
            "email_sent": False,
            "email_delivery": True,
            "message": "Account created, but sending the verification email failed. Please retry resending verification shortly.",
        }

    return {
        "ok": True,
        "email_verification_required": True,
        "email_sent": False,
        "email_delivery": False,
        "message": "Account created (pending verification). Email verification delivery is currently unavailable on this server.",
    }


class VerifyEmailPayload(BaseModel):
    token: str


@router.post("/api/auth/verify-email")
def verify_email(r: Request, payload: VerifyEmailPayload):
    verify_csrf(r)
    _rate_limit(r, "verify", 15, 600)
    uid = consume_auth_token(payload.token.strip(), "verify_email")
    if not uid:
        raise HTTPException(400, "Verification token is invalid or has expired.")
    verified_user = mark_user_email_verified(uid)
    if not verified_user:
        raise HTTPException(404, "Account not found.")
    return {"ok": True, "verified": True, "message": "Email address verified. You can now sign in."}


class ResendVerificationPayload(BaseModel):
    email: str


@router.post("/api/auth/resend-verification")
def resend_verification(r: Request, payload: ResendVerificationPayload):
    verify_csrf(r)
    email = validate_email_address(payload.email)
    _rate_limit(r, "forgot", 5, 600, suffix=email)
    if not is_email_delivery_configured():
        raise HTTPException(
            503,
            "Email verification delivery is currently unavailable on this server.",
        )
    u = get_user_by_email(email)
    if u and u.get("password_hash") and not u.get("email_verified"):
        tok = create_auth_token(u["id"], "verify_email", VERIFY_TOKEN_TTL_SECONDS)
        verify_link = f"{FRONT}?verify_token={quote(tok)}"
        try:
            send_auth_email(
                email,
                "Verify your OpenSource Radar email address",
                (
                    f"Hello {u['full_name']},\n\n"
                    f"Confirm your OpenSource Radar account:\n{verify_link}\n\n"
                    "This single-use link expires in 24 hours.\n"
                ),
            )
        except (RuntimeError, OSError, httpx.HTTPError):
            # Preserve generic response regardless of downstream provider failure.
            pass
    return {
        "ok": True,
        "message": "If an unverified Radar account exists for that email, a verification link has been sent.",
    }


class LoginPayload(BaseModel):
    email: str
    password: str


@router.post("/api/auth/login")
def password_login(r: Request, payload: LoginPayload):
    verify_csrf(r)
    email = validate_email_address(payload.email)
    _rate_limit(r, "login", 10, 300, suffix=email)
    if not payload.password:
        raise HTTPException(400, "Password is required.")

    user_rec = get_user_by_email(email)
    pw_hash = user_rec.get("password_hash") if user_rec else None
    if not verify_password(pw_hash, payload.password):
        raise HTTPException(401, "Invalid email or password.")
    if not user_rec or not user_rec.get("email_verified"):
        raise HTTPException(
            403,
            "Verify your email address before signing in. Check your inbox or request a new verification link.",
        )

    sess_data = _create_user_session(r, user_rec, provider="email")
    return {
        "ok": True,
        "authenticated": True,
        "user": {
            "user_id": user_rec["id"],
            "name": sess_data["name"],
            "email": sess_data["email"],
            "email_verified": sess_data["email_verified"],
            "provider": "email",
        },
    }


class ForgotPasswordPayload(BaseModel):
    email: str


@router.post("/api/auth/forgot-password")
def forgot_password(r: Request, payload: ForgotPasswordPayload):
    verify_csrf(r)
    email = validate_email_address(payload.email)
    _rate_limit(r, "forgot", 5, 600, suffix=email)
    if not is_email_delivery_configured():
        raise HTTPException(
            503,
            "Password reset emails are currently unavailable on this server.",
        )
    user_rec = get_user_by_email(email)
    if user_rec and user_rec.get("password_hash"):
        reset_tok = create_auth_token(user_rec["id"], "reset_password", RESET_TOKEN_TTL_SECONDS)
        reset_link = f"{FRONT}?reset_token={quote(reset_tok)}"
        try:
            send_auth_email(
                email,
                "Reset your OpenSource Radar password",
                (
                    f"Hello {user_rec['full_name']},\n\n"
                    "Use this single-use link (valid for 30 minutes) to set a new OpenSource Radar password:\n"
                    f"{reset_link}\n\n"
                    "If you did not request a password reset, you can ignore this email.\n"
                ),
            )
        except (RuntimeError, OSError, httpx.HTTPError):
            # Return the same generic confirmation for known and unknown emails even when delivery errors occur.
            pass
    return {
        "ok": True,
        "email_sent": True,
        "message": "If an account with a Radar password matches that email, a password reset link has been sent.",
    }


class ResetPasswordPayload(BaseModel):
    token: str
    password: str
    confirm_password: str


@router.post("/api/auth/reset-password")
def reset_password(r: Request, payload: ResetPasswordPayload):
    verify_csrf(r)
    _rate_limit(r, "reset", 10, 600)
    if payload.password != payload.confirm_password:
        raise HTTPException(400, "Passwords do not match.")
    validate_password_strength(payload.password)
    uid = consume_auth_token(payload.token.strip(), "reset_password")
    if not uid:
        raise HTTPException(400, "Password reset token is invalid or has expired.")
    user_rec = get_user_by_id(uid)
    if not user_rec:
        raise HTTPException(404, "Account not found.")
    new_hash = PASSWORD_HASHER.hash(payload.password)
    update_user_password(uid, new_hash)
    # Invalidate every existing active session for this user after password change.
    _revoke_user_sessions(uid)
    r.session.pop("sid", None)
    return {"ok": True, "message": "Password reset complete. Sign in with your new password."}


class SetPasswordPayload(BaseModel):
    current_password: str = ""
    password: str
    confirm_password: str


@router.post("/api/auth/set-password")
def set_account_password(r: Request, payload: SetPasswordPayload):
    verify_csrf(r)
    sess = require_session(r)
    uid = sess.get("user_id")
    user_rec = get_user_by_id(uid) if uid else None
    if not user_rec:
        raise HTTPException(404, "User account not found.")
    if payload.password != payload.confirm_password:
        raise HTTPException(400, "Passwords do not match.")
    validate_password_strength(payload.password, user_rec.get("email", ""))
    if user_rec.get("password_hash"):
        if not verify_password(user_rec["password_hash"], payload.current_password):
            raise HTTPException(401, "Current Radar password is incorrect.")
    new_hash = PASSWORD_HASHER.hash(payload.password)
    update_user_password(uid, new_hash)
    sess["has_password"] = True
    return {"ok": True, "has_password": True, "message": "Radar password saved."}


@router.get("/api/auth/google")
def google_login(r: Request, intent: str = "login"):
    if intent not in ("login", "link"):
        raise HTTPException(400, "Invalid Google authentication intent")
    tx_extra: dict = {"provider": "google", "intent": intent}
    if intent == "link":
        sess = require_session(r)
        current_sid = r.session.get("sid")
        if not current_sid or not sess.get("user_id"):
            raise HTTPException(401, "Sign in before linking a Google account.")
        if not sess.get("email_verified"):
            raise HTTPException(403, "Verify your account email before linking Google.")
        tx_extra["sid"] = current_sid
        tx_extra["user_id"] = sess["user_id"]
        tx_extra["owner"] = sess["owner"]
        tx_extra["expected_email"] = normalize_email(sess.get("email") or "")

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
            **tx_extra,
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

    sub = claims["sub"]
    claims_email = normalize_email(claims.get("email") or "")
    claims_email_verified = bool(claims.get("email_verified"))

    if tx.get("intent") == "link":
        current_sid = r.session.get("sid")
        live_db = get_server_session(current_sid) if isinstance(current_sid, str) else None
        if not live_db or current_sid != tx.get("sid") or live_db.get("user_id") != tx.get("user_id"):
            raise HTTPException(
                401,
                "Active session ended or changed while linking Google.",
                headers={"X-Radar-Auth-Error": "session_expired"},
            )
        if not claims_email_verified or claims_email != tx.get("expected_email"):
            return RedirectResponse(
                f"{FRONT}?auth_error={quote('Google account verified email must match your verified Radar email to link.')}"
            )
        existing_google_owner = get_user_by_google_sub(sub)
        if existing_google_owner and existing_google_owner["id"] != tx["user_id"]:
            return RedirectResponse(
                f"{FRONT}?auth_error={quote('This Google account is already linked to another Radar account.')}"
            )
        live_sess = _hydrate_session(live_db, _request_cipher(r))
        if not live_sess:
            raise HTTPException(401, "Session ended.", headers={"X-Radar-Auth-Error": "session_expired"})
        updated_user = link_google_to_user(tx["user_id"], sub, claims.get("picture"))
        if not updated_user:
            raise HTTPException(404, "Account not found.")
        _create_user_session(r, updated_user, provider=live_sess.get("provider", "email"), github=live_sess.get("github"))
        return RedirectResponse(FRONT)

    # Normal Google login: match strictly on stable Google sub (NEVER auto-link merely by email!).
    user_rec = get_user_by_google_sub(sub)
    if not user_rec:
        existing_email_user = get_user_by_email(claims_email) if claims_email else None
        if existing_email_user:
            return RedirectResponse(
                f"{FRONT}?auth_error={quote('An account with this email already exists. Sign in with your Radar password and explicitly link Google in Settings.')}"
            )
        user_rec = create_google_user(
            sub,
            claims_email,
            claims.get("name") or claims_email or "Google User",
            claims_email_verified,
            claims.get("picture"),
        )
    else:
        refreshed = update_google_profile_fields(user_rec["id"], claims.get("name"), claims.get("picture"))
        if refreshed:
            user_rec = refreshed

    _create_user_session(r, user_rec, provider="google")
    return RedirectResponse(FRONT)


@router.get("/api/auth/github")
def login(r: Request):
    sess = require_session(r)
    current_sid = r.session.get("sid")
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
            "user_id": sess.get("user_id"),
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

    # Re-verify persistent session after network awaits and atomically claim/revoke current_sid
    live_db = get_server_session(current_sid)
    user_rec = get_user_by_id(live_db["user_id"]) if live_db else None
    if (
        not live_db
        or not user_rec
        or live_db.get("storage_owner") != tx.get("owner")
        or not revoke_server_session(current_sid)
    ):
        raise HTTPException(
            401,
            "Session ended, expired, or rotated while linking GitHub; sign in and retry.",
            headers={"X-Radar-Auth-Error": "session_expired"},
        )

    _purge_sid_transactions(current_sid)
    cipher = _request_cipher(r)
    gh_meta = {
        "login": u["login"],
        "avatar": u.get("avatar_url"),
        "name": u.get("name"),
        "html_url": u.get("html_url"),
        "public_repos": u.get("public_repos", 0),
        "followers": u.get("followers", 0),
    }
    new_sid, _ = create_server_session(
        user_rec["id"],
        user_rec["storage_owner"],
        live_db["provider"],
        SESSION_TTL_SECONDS,
        github_data=gh_meta,
        github_token_enc=_encrypt_secret(cipher, access),
    )
    r.session["sid"] = new_sid
    return RedirectResponse(FRONT)


@router.post("/api/auth/github/disconnect")
def disconnect_github(r: Request):
    verify_csrf(r)
    sess = require_session(r)
    old_sid = r.session.get("sid")
    if isinstance(old_sid, str) and old_sid:
        revoke_server_session(old_sid)
        _purge_sid_transactions(old_sid)
    old_gh_tx = r.session.pop("oauth_github_tx", None)
    if isinstance(old_gh_tx, str):
        oauth_transactions.pop(old_gh_tx, None)
    new_sid, _ = create_server_session(
        sess["user_id"],
        sess["owner"],
        sess.get("provider", "email"),
        SESSION_TTL_SECONDS,
        github_data=None,
        github_token_enc=None,
    )
    r.session["sid"] = new_sid
    return {
        "ok": True,
        "github_connected": False,
        "note": "Server session token cleared. To revoke GitHub OAuth app consent permanently, remove OpenSource Radar in GitHub Settings -> Applications -> Authorized OAuth Apps.",
    }


@router.post("/api/auth/logout")
def logout(r: Request):
    verify_csrf(r)
    old_sid = r.session.pop("sid", None)
    if isinstance(old_sid, str) and old_sid:
        revoke_server_session(old_sid)
        _purge_sid_transactions(old_sid)
    for tx_key in ("oauth_google_tx", "oauth_github_tx"):
        old_tx = r.session.pop(tx_key, None)
        if isinstance(old_tx, str):
            oauth_transactions.pop(old_tx, None)
    r.session.pop("issued_at", None)
    r.session.pop("guest", None)
    return {"ok": True, "csrf_token": _ensure_csrf(r)}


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
    require_session(r)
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
    require_session(r)
    return await analyze(owner + "/" + repo, number, token(r))


@router.get("/api/files/{owner}/{repo}")
async def list_files(r: Request, owner: str, repo: str, branch: str = "", q: str = ""):
    require_session(r)
    return await repo_files(owner + "/" + repo, branch=branch or None, query=q, token=token(r))


@router.get("/api/saved")
def list_saved(r: Request):
    return saved(user(r))


@router.post("/api/saved")
def mark(r: Request, issue: dict):
    verify_csrf(r)
    owner = user(r)
    if not all(k in issue for k in ("id", "repo", "number", "title", "url")):
        raise HTTPException(400, "Invalid issue")
    safe_repo(issue["repo"])
    return save(owner, issue)


@router.delete("/api/saved/{issue_id}")
def unmark(r: Request, issue_id: str):
    verify_csrf(r)
    owner = user(r)
    if not issue_id or len(issue_id) > 64:
        raise HTTPException(400, "Invalid issue id")
    return remove_saved(owner, issue_id)


class StageUpdate(BaseModel):
    stage: str


@router.patch("/api/saved/{issue_id}/stage")
def set_saved_stage(r: Request, issue_id: str, payload: StageUpdate):
    verify_csrf(r)
    owner = user(r)
    if not issue_id or len(issue_id) > 64:
        raise HTTPException(400, "Invalid issue id")
    if payload.stage not in PIPELINE_STAGES:
        raise HTTPException(400, "Invalid pipeline stage")
    updated = update_saved_stage(owner, issue_id, payload.stage)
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
    verify_csrf(r)
    require_session(r)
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
    verify_csrf(r)
    owner_key = user(r)
    full_repo = safe_repo(owner + "/" + repo)
    if number < 1:
        raise HTTPException(400, "Invalid issue number")
    if payload.stage not in PIPELINE_STAGES:
        raise HTTPException(400, "Invalid pipeline stage")
    for p_item in payload.target_paths:
        safe_file_path(p_item)
    return save_plan(owner_key, full_repo, number, payload.model_dump())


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


def _complete_pr_total(result):
    total = result.get("total_count")
    if result.get("incomplete_results") or type(total) is not int or total < len(result.get("items", [])):
        return None
    return total


async def _public_pr_history(login, gh_token, limit, *, client=None):
    """Keep a recent list separate from the counts across all public PRs."""
    query = f"is:pr is:public author:{login}"

    async def search(qualifier="", **params):
        return await gh(
            "/search/issues", gh_token, client=client, nocache=bool(gh_token),
            params={"q": query + qualifier, **params},
        )

    # One request covers most contributors. Only expose the original recent list.
    page = await search(sort="updated", order="desc", per_page=100)
    raw = page.get("items", [])
    total = _complete_pr_total(page)
    items, page_counts = _summarize_pr_items(raw)
    items = items[:limit]
    if total == len(raw):
        return {"items": items, "counts": page_counts, "total": total, "counts_partial": False}

    def partial():
        _, recent = _summarize_pr_items(raw[:limit])
        return {"items": items, "counts": recent, "total": total, "counts_partial": True}

    if total is None:
        return partial()

    # Avoid walking the search result window. All three counts must agree with
    # the total and cover every PR on the first page, even past the UI limit.
    counts = {}
    for state, qualifier in (("open", "is:open"), ("merged", "is:merged"), ("closed", "is:closed is:unmerged")):
        try:
            result = await search(f" {qualifier}", per_page=1)
        except HTTPException as exc:
            if exc.status_code != 429:
                raise
            return partial()
        count = _complete_pr_total(result)
        if count is None or count < page_counts[state]:
            return partial()
        counts[state] = count
    if sum(counts.values()) != total:
        return partial()
    return {"items": items, "counts": counts, "total": total, "counts_partial": False}


@router.get("/api/contributions")
async def contributions(r: Request):
    sess = require_session(r)
    gh_info = sess.get("github")
    if not gh_info:
        return {"connected": False, "google_authenticated": bool(sess.get("google_linked")), "items": []}
    history = await _public_pr_history(gh_info["login"], gh_info["token"], 30)
    return {"connected": True, "login": gh_info["login"], **history}


@router.get("/api/github/overview")
async def github_overview(r: Request):
    sess = require_session(r)
    gh_info = sess.get("github")
    if not gh_info:
        return {
            "google_authenticated": bool(sess.get("google_linked")),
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
        history = await _public_pr_history(verified_login, gh_token, 20, client=client)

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
        "prs": history["items"],
        "counts": history["counts"],
        "total": history["total"],
        "counts_partial": history["counts_partial"],
        "opportunities": opportunities[:8],
        "opportunities_note": opp_note,
    }


@router.get("/api/contributions/public")
async def public_contributions(r: Request, username: str):
    require_session(r)
    clean_user = safe_owner(username.strip())
    try:
        history = await _public_pr_history(clean_user, token(r), 30)
    except HTTPException as exc:
        if exc.status_code == 422:
            raise HTTPException(
                404,
                f"GitHub user '@{clean_user}' could not be searched or does not have searchable public PRs.",
            ) from exc
        raise
    return {
        "mode": "public_lookup",
        "authenticated": False,
        "username": clean_user,
        "note": (
            f"Read-only public GitHub PR search for @{clean_user}. "
            "Does not authenticate or verify account ownership."
        ),
        **history,
    }


@router.get("/api/reviews/{owner}/{repo}/{number}")
async def reviews(r: Request, owner: str, repo: str, number: int):
    require_session(r)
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
def readiness_endpoint(r: Request, x: Readiness):
    verify_csrf(r)
    require_session(r)
    return readiness(x)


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
    verify_csrf(r)
    require_session(r)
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
    resolved_secret = resolve_session_secret(
        key_path=session_key_path,
        secure=is_secure,
        configured_secret=configured_secret,
    )
    app_instance = FastAPI(title="OpenSource Radar", version="0.5.0")
    app_instance.state.token_cipher = build_token_cipher(resolved_secret)
    app_instance.add_middleware(
        SessionMiddleware,
        secret_key=resolved_secret,
        max_age=SESSION_TTL_SECONDS,
        https_only=is_secure,
        same_site="none" if CROSS_SITE else "lax",
    )
    app_instance.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
    )
    app_instance.include_router(router)
    return app_instance


app = create_app()
