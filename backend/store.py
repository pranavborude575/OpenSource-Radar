import datetime
import hashlib
import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

DB = Path(__file__).with_name("radar.db")
PIPELINE_STAGES = ("discovered", "analyzing", "planned", "testing", "ready")


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def normalize_stage(stage: str | None, default: str = "discovered") -> str:
    if stage in PIPELINE_STAGES:
        return stage
    return default


def _supabase_key() -> str:
    return (
        (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
        or (os.getenv("SUPABASE_SECRET_KEY") or "").strip()
    )


def remote():
    return bool((os.getenv("SUPABASE_URL") or "").strip() and _supabase_key())


def _sup(table, method, params=None, body=None):
    key = _supabase_key()
    base = os.environ["SUPABASE_URL"].rstrip("/") + f"/rest/v1/{table}"
    headers = {
        "apikey": key,
        "Prefer": "resolution=merge-duplicates,return=representation",
    }
    # Legacy Supabase service_role keys are JWTs; opaque sb_secret_ keys must use apikey only (rejected as Bearer).
    if key and not key.startswith(("sb_secret_", "sb_publishable_")):
        headers["Authorization"] = "Bearer " + key
    with httpx.Client(timeout=15, headers=headers) as c:
        r = c.request(method, base, params=params, json=body)
        r.raise_for_status()
        return r.json() if r.content else []


def sup(method, user, body=None):
    params = (
        {"owner": f"eq.{user}", "select": "issue,saved_at", "order": "saved_at.desc"}
        if method == "GET"
        else {"on_conflict": "owner,issue_id"}
    )
    return _sup("radar_saved", method, params=params, body=body)


@contextmanager
def conn():
    c = sqlite3.connect(DB)
    try:
        with c:
            c.execute(
                "create table if not exists saved(owner text, issue_id text, issue text, primary key(owner,issue_id))"
            )
            c.execute(
                "create table if not exists plans("
                "owner text, repo text, number integer, plan_data text, "
                "updated_at text default current_timestamp, primary key(owner,repo,number))"
            )
            c.execute(
                "create table if not exists users("
                "id text primary key, "
                "storage_owner text not null unique, "
                "email text not null, "
                "full_name text not null default '', "
                "password_hash text, "
                "email_verified integer not null default 0, "
                "google_sub text unique, "
                "picture text, "
                "created_at text not null, "
                "updated_at text not null)"
            )
            c.execute(
                "create unique index if not exists idx_users_email_lower on users(lower(email)) where email != ''"
            )
            c.execute(
                "create table if not exists auth_tokens("
                "token_hash text primary key, "
                "user_id text not null, "
                "token_type text not null, "
                "expires_at real not null, "
                "used_at real, "
                "created_at text not null)"
            )
            c.execute(
                "create index if not exists idx_auth_tokens_user_type on auth_tokens(user_id, token_type)"
            )
            c.execute(
                "create table if not exists sessions("
                "sid_hash text primary key, "
                "user_id text not null, "
                "storage_owner text not null, "
                "provider text not null, "
                "github_connected integer not null default 0, "
                "github_data text, "
                "github_token_enc text, "
                "expires_at real not null, "
                "revoked_at real, "
                "created_at text not null, "
                "updated_at text not null)"
            )
            c.execute(
                "create index if not exists idx_sessions_user_id on sessions(user_id)"
            )
            c.execute(
                "create index if not exists idx_sessions_expires_at on sessions(expires_at)"
            )
            yield c
    finally:
        c.close()


def _normalize_saved_issue(raw: dict, fallback_saved_at: str | None = None) -> dict:
    item = dict(raw)
    item["stage"] = normalize_stage(item.get("stage"), "discovered")
    if not item.get("saved_at"):
        item["saved_at"] = fallback_saved_at or item.get("stage_updated_at") or _now_iso()
    if not item.get("stage_updated_at"):
        item["stage_updated_at"] = item["saved_at"]
    return item


def saved(user):
    if remote():
        return [_normalize_saved_issue(x["issue"], x.get("saved_at")) for x in sup("GET", user)]
    with conn() as c:
        return [
            _normalize_saved_issue(json.loads(x[0]))
            for x in c.execute("select issue from saved where owner=?", (user,))
        ]


def save(user, issue):
    now = _now_iso()
    payload = dict(issue)
    payload["stage"] = normalize_stage(payload.get("stage"), "discovered")
    if not payload.get("saved_at"):
        payload["saved_at"] = now
    if not payload.get("stage_updated_at"):
        payload["stage_updated_at"] = now

    if remote():
        sup("POST", user, {"owner": user, "issue_id": str(payload["id"]), "issue": payload})
    else:
        with conn() as c:
            c.execute(
                "insert or replace into saved(owner, issue_id, issue) values(?,?,?)",
                (user, str(payload["id"]), json.dumps(payload)),
            )
    return payload


def update_saved_stage(user, issue_id, stage: str):
    if stage not in PIPELINE_STAGES:
        raise ValueError(f"Unsupported pipeline stage: {stage}")
    issue_id_str = str(issue_id)
    now = _now_iso()

    items = saved(user)
    target = next((x for x in items if str(x.get("id")) == issue_id_str), None)
    if not target:
        return None
    target["stage"] = stage
    target["stage_updated_at"] = now
    return save(user, target)


def sync_saved_stage_by_repo(user, repo: str, number: int, stage: str):
    if stage not in PIPELINE_STAGES:
        return None
    items = saved(user)
    target = next(
        (x for x in items if x.get("repo") == repo and int(x.get("number", 0)) == int(number)),
        None,
    )
    if not target:
        return None
    if target.get("stage") == stage:
        return target
    target["stage"] = stage
    target["stage_updated_at"] = _now_iso()
    return save(user, target)


def remove_saved(user, issue_id):
    issue_id_str = str(issue_id)
    if remote():
        _sup(
            "radar_saved",
            "DELETE",
            params={"owner": f"eq.{user}", "issue_id": f"eq.{issue_id_str}"},
        )
        return {"deleted": True, "issue_id": issue_id_str}
    with conn() as c:
        cur = c.execute(
            "delete from saved where owner=? and issue_id=?",
            (user, issue_id_str),
        )
        return {"deleted": cur.rowcount > 0, "issue_id": issue_id_str}


def get_plan(user, repo, number):
    if remote():
        rows = _sup(
            "radar_plans",
            "GET",
            params={
                "owner": f"eq.{user}",
                "repo": f"eq.{repo}",
                "number": f"eq.{number}",
                "select": "plan_data,updated_at",
            },
        )
        if not rows:
            return None
        data = dict(rows[0]["plan_data"])
        data["stage"] = normalize_stage(data.get("stage"), "planned")
        data["updated_at"] = rows[0].get("updated_at")
        return data
    with conn() as c:
        row = c.execute(
            "select plan_data, updated_at from plans where owner=? and repo=? and number=?",
            (user, repo, number),
        ).fetchone()
        if not row:
            return None
        data = json.loads(row[0])
        data["stage"] = normalize_stage(data.get("stage"), "planned")
        data["updated_at"] = row[1]
        return data


def save_plan(user, repo, number, plan_data):
    now = _now_iso()
    stored = dict(plan_data)
    stored["stage"] = normalize_stage(stored.get("stage"), "planned")
    stored["stage_updated_at"] = stored.get("stage_updated_at") or now

    if remote():
        rows = _sup(
            "radar_plans",
            "POST",
            params={"on_conflict": "owner,repo,number"},
            body={
                "owner": user,
                "repo": repo,
                "number": int(number),
                "plan_data": stored,
            },
        )
        sync_saved_stage_by_repo(user, repo, number, stored["stage"])
        out = dict(stored)
        if rows:
            out["updated_at"] = rows[0].get("updated_at")
        return out
    with conn() as c:
        c.execute(
            "insert or replace into plans(owner, repo, number, plan_data, updated_at) "
            "values(?,?,?,?,current_timestamp)",
            (user, repo, int(number), json.dumps(stored)),
        )
    sync_saved_stage_by_repo(user, repo, number, stored["stage"])
    return get_plan(user, repo, number)


# --- V4 User Accounts & Single-Use Auth Tokens (SQLite + Supabase) ---


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256((raw_token or "").encode("utf-8")).hexdigest()


def _row_to_user(row) -> dict | None:
    if not row:
        return None
    if isinstance(row, dict):
        u = dict(row)
        u["email_verified"] = bool(u.get("email_verified"))
        return u
    return {
        "id": row[0],
        "storage_owner": row[1],
        "email": row[2],
        "full_name": row[3],
        "password_hash": row[4],
        "email_verified": bool(row[5]),
        "google_sub": row[6],
        "picture": row[7],
        "created_at": row[8],
        "updated_at": row[9],
    }


def get_user_by_id(user_id: str) -> dict | None:
    if not user_id:
        return None
    if remote():
        rows = _sup("radar_users", "GET", params={"id": f"eq.{user_id}", "select": "*"})
        return _row_to_user(rows[0]) if rows else None
    with conn() as c:
        row = c.execute(
            "select id, storage_owner, email, full_name, password_hash, email_verified, google_sub, picture, created_at, updated_at from users where id=?",
            (user_id,),
        ).fetchone()
        return _row_to_user(row)


def get_user_by_email(email: str) -> dict | None:
    norm = normalize_email(email)
    if not norm:
        return None
    if remote():
        rows = _sup("radar_users", "GET", params={"email": f"ilike.{norm}", "select": "*"})
        for item in rows:
            if normalize_email(item.get("email", "")) == norm:
                return _row_to_user(item)
        return None
    with conn() as c:
        row = c.execute(
            "select id, storage_owner, email, full_name, password_hash, email_verified, google_sub, picture, created_at, updated_at from users where lower(email)=?",
            (norm,),
        ).fetchone()
        return _row_to_user(row)


def get_user_by_google_sub(google_sub: str) -> dict | None:
    if not google_sub:
        return None
    if remote():
        rows = _sup("radar_users", "GET", params={"google_sub": f"eq.{google_sub}", "select": "*"})
        return _row_to_user(rows[0]) if rows else None
    with conn() as c:
        row = c.execute(
            "select id, storage_owner, email, full_name, password_hash, email_verified, google_sub, picture, created_at, updated_at from users where google_sub=?",
            (google_sub,),
        ).fetchone()
        return _row_to_user(row)


def create_email_user(full_name: str, email: str, password_hash: str) -> dict | None:
    """Create a local password account; returns None if email already exists."""
    norm = normalize_email(email)
    now = _now_iso()
    uid = "usr_" + secrets.token_hex(12)
    storage_owner = "user:" + uid
    if get_user_by_email(norm):
        return None

    if remote():
        rows = _sup(
            "radar_users",
            "POST",
            body={
                "id": uid,
                "storage_owner": storage_owner,
                "email": norm,
                "full_name": full_name.strip(),
                "password_hash": password_hash,
                "email_verified": False,
                "google_sub": None,
                "picture": None,
                "created_at": now,
                "updated_at": now,
            },
        )
        return _row_to_user(rows[0]) if rows else get_user_by_id(uid)

    try:
        with conn() as c:
            c.execute(
                "insert into users(id, storage_owner, email, full_name, password_hash, email_verified, google_sub, picture, created_at, updated_at) "
                "values(?,?,?,?,?,?,?,?,?,?)",
                (uid, storage_owner, norm, full_name.strip(), password_hash, 0, None, None, now, now),
            )
    except sqlite3.IntegrityError:
        return None
    return get_user_by_id(uid)


def create_google_user(
    google_sub: str,
    email: str,
    full_name: str,
    email_verified: bool,
    picture: str | None = None,
) -> dict:
    """Create a Google-originated user preserving V3 `google:<sub>` storage_owner."""
    norm = normalize_email(email)
    now = _now_iso()
    uid = "usr_" + secrets.token_hex(12)
    # Preserve pre-existing V3 Google saved issues & plans seamlessly.
    storage_owner = f"google:{google_sub}"

    if remote():
        rows = _sup(
            "radar_users",
            "POST",
            body={
                "id": uid,
                "storage_owner": storage_owner,
                "email": norm,
                "full_name": (full_name or norm or "Google User").strip(),
                "password_hash": None,
                "email_verified": bool(email_verified),
                "google_sub": google_sub,
                "picture": picture,
                "created_at": now,
                "updated_at": now,
            },
        )
        return _row_to_user(rows[0]) if rows else get_user_by_id(uid)

    with conn() as c:
        c.execute(
            "insert into users(id, storage_owner, email, full_name, password_hash, email_verified, google_sub, picture, created_at, updated_at) "
            "values(?,?,?,?,?,?,?,?,?,?)",
            (
                uid,
                storage_owner,
                norm,
                (full_name or norm or "Google User").strip(),
                None,
                1 if email_verified else 0,
                google_sub,
                picture,
                now,
                now,
            ),
        )
    return get_user_by_id(uid)


def update_google_profile_fields(user_id: str, full_name: str | None, picture: str | None) -> dict | None:
    now = _now_iso()
    existing = get_user_by_id(user_id)
    if not existing:
        return None
    next_name = (full_name or existing["full_name"]).strip()
    next_pic = picture if picture is not None else existing.get("picture")
    if remote():
        rows = _sup(
            "radar_users",
            "PATCH",
            params={"id": f"eq.{user_id}"},
            body={"full_name": next_name, "picture": next_pic, "updated_at": now},
        )
        return _row_to_user(rows[0]) if rows else get_user_by_id(user_id)
    with conn() as c:
        c.execute(
            "update users set full_name=?, picture=?, updated_at=? where id=?",
            (next_name, next_pic, now, user_id),
        )
    return get_user_by_id(user_id)


def link_google_to_user(user_id: str, google_sub: str, picture: str | None = None) -> dict | None:
    now = _now_iso()
    if remote():
        rows = _sup(
            "radar_users",
            "PATCH",
            params={"id": f"eq.{user_id}"},
            body={"google_sub": google_sub, "picture": picture, "updated_at": now},
        )
        return _row_to_user(rows[0]) if rows else get_user_by_id(user_id)
    with conn() as c:
        c.execute(
            "update users set google_sub=?, picture=coalesce(?, picture), updated_at=? where id=?",
            (google_sub, picture, now, user_id),
        )
    return get_user_by_id(user_id)


def mark_user_email_verified(user_id: str) -> dict | None:
    now = _now_iso()
    if remote():
        rows = _sup(
            "radar_users",
            "PATCH",
            params={"id": f"eq.{user_id}"},
            body={"email_verified": True, "updated_at": now},
        )
        return _row_to_user(rows[0]) if rows else get_user_by_id(user_id)
    with conn() as c:
        c.execute("update users set email_verified=1, updated_at=? where id=?", (now, user_id))
    return get_user_by_id(user_id)


def update_user_password(user_id: str, password_hash: str) -> dict | None:
    now = _now_iso()
    if remote():
        rows = _sup(
            "radar_users",
            "PATCH",
            params={"id": f"eq.{user_id}"},
            body={"password_hash": password_hash, "updated_at": now},
        )
        return _row_to_user(rows[0]) if rows else get_user_by_id(user_id)
    with conn() as c:
        c.execute(
            "update users set password_hash=?, updated_at=? where id=?",
            (password_hash, now, user_id),
        )
    return get_user_by_id(user_id)


def create_auth_token(user_id: str, token_type: str, ttl_seconds: int) -> str:
    """Create a single-use expiring token and persist only its SHA-256 digest."""
    raw = secrets.token_urlsafe(32)
    digest = _hash_token(raw)
    now_ts = time.time()
    exp_ts = now_ts + max(60, int(ttl_seconds))
    now_iso = _now_iso()

    if remote():
        # Mark prior unused tokens of same type as consumed so latest token supersedes older ones.
        _sup(
            "radar_auth_tokens",
            "PATCH",
            params={"user_id": f"eq.{user_id}", "token_type": f"eq.{token_type}", "used_at": "is.null"},
            body={"used_at": now_ts},
        )
        _sup(
            "radar_auth_tokens",
            "POST",
            body={
                "token_hash": digest,
                "user_id": user_id,
                "token_type": token_type,
                "expires_at": exp_ts,
                "used_at": None,
                "created_at": now_iso,
            },
        )
        return raw

    with conn() as c:
        c.execute(
            "update auth_tokens set used_at=? where user_id=? and token_type=? and used_at is null",
            (now_ts, user_id, token_type),
        )
        c.execute(
            "insert into auth_tokens(token_hash, user_id, token_type, expires_at, used_at, created_at) "
            "values(?,?,?,?,?,?)",
            (digest, user_id, token_type, exp_ts, None, now_iso),
        )
    return raw


def consume_auth_token(raw_token: str, expected_type: str) -> str | None:
    """Atomically verify and consume an unexpired single-use token, returning user_id."""
    if not raw_token or not isinstance(raw_token, str):
        return None
    digest = _hash_token(raw_token)
    now_ts = time.time()

    if remote():
        rows = _sup(
            "radar_auth_tokens",
            "GET",
            params={
                "token_hash": f"eq.{digest}",
                "token_type": f"eq.{expected_type}",
                "used_at": "is.null",
                "select": "user_id,expires_at",
            },
        )
        if not rows or float(rows[0].get("expires_at", 0)) < now_ts:
            return None
        patched = _sup(
            "radar_auth_tokens",
            "PATCH",
            params={"token_hash": f"eq.{digest}", "used_at": "is.null"},
            body={"used_at": now_ts},
        )
        if not patched:
            return None
        return rows[0]["user_id"]

    with conn() as c:
        row = c.execute(
            "select user_id, expires_at, used_at from auth_tokens where token_hash=? and token_type=?",
            (digest, expected_type),
        ).fetchone()
        if not row or row[2] is not None or float(row[1]) < now_ts:
            return None
        cur = c.execute(
            "update auth_tokens set used_at=? where token_hash=? and token_type=? and used_at is null",
            (now_ts, digest, expected_type),
        )
        if cur.rowcount != 1:
            return None
        return row[0]


# --- V5 Persistent Server-Side Sessions (Hashed SID, Encrypted GitHub Token) ---


def hash_session_id(raw_sid: str) -> str:
    return hashlib.sha256((raw_sid or "").encode("utf-8")).hexdigest()


def _row_to_server_session(row) -> dict | None:
    if not row:
        return None
    if isinstance(row, dict):
        gh_data = row.get("github_data")
        if isinstance(gh_data, str):
            try:
                gh_data = json.loads(gh_data)
            except Exception:
                gh_data = None
        return {
            "sid_hash": row["sid_hash"],
            "user_id": row["user_id"],
            "storage_owner": row["storage_owner"],
            "owner": row["storage_owner"],
            "provider": row["provider"],
            "github_connected": bool(row.get("github_connected")),
            "github_data": gh_data if isinstance(gh_data, dict) else None,
            "github_token_enc": row.get("github_token_enc"),
            "expires_at": float(row["expires_at"]),
            "revoked_at": float(row["revoked_at"]) if row.get("revoked_at") is not None else None,
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at"),
        }
    gh_data = None
    if row[5]:
        try:
            parsed = json.loads(row[5])
            if isinstance(parsed, dict):
                gh_data = parsed
        except Exception:
            gh_data = None
    return {
        "sid_hash": row[0],
        "user_id": row[1],
        "storage_owner": row[2],
        "owner": row[2],
        "provider": row[3],
        "github_connected": bool(row[4]),
        "github_data": gh_data,
        "github_token_enc": row[6],
        "expires_at": float(row[7]),
        "revoked_at": float(row[8]) if row[8] is not None else None,
        "created_at": row[9],
        "updated_at": row[10],
    }


def _prune_stale_sessions(now_ts: float):
    """Best-effort cleanup of expired or long-revoked sessions."""
    stale_revoked_cutoff = now_ts - 86400.0
    if remote():
        try:
            _sup("radar_sessions", "DELETE", params={"expires_at": f"lt.{now_ts}"})
        except httpx.HTTPError:
            pass
        return
    with conn() as c:
        c.execute(
            "delete from sessions where expires_at <= ? or (revoked_at is not null and revoked_at < ?)",
            (now_ts, stale_revoked_cutoff),
        )


def create_server_session(
    user_id: str,
    storage_owner: str,
    provider: str,
    ttl_seconds: int,
    github_data: dict | None = None,
    github_token_enc: str | None = None,
) -> tuple[str, dict]:
    raw_sid = secrets.token_urlsafe(32)
    sid_hash = hash_session_id(raw_sid)
    now_ts = time.time()
    exp_ts = now_ts + max(60, int(ttl_seconds))
    now_iso = _now_iso()
    has_gh = bool(github_data and github_token_enc)
    safe_gh_meta = dict(github_data) if (has_gh and isinstance(github_data, dict)) else None
    if safe_gh_meta:
        safe_gh_meta.pop("token", None)

    _prune_stale_sessions(now_ts)

    if remote():
        rows = _sup(
            "radar_sessions",
            "POST",
            body={
                "sid_hash": sid_hash,
                "user_id": user_id,
                "storage_owner": storage_owner,
                "provider": provider,
                "github_connected": has_gh,
                "github_data": safe_gh_meta,
                "github_token_enc": github_token_enc if has_gh else None,
                "expires_at": exp_ts,
                "revoked_at": None,
                "created_at": now_iso,
                "updated_at": now_iso,
            },
        )
        rec = _row_to_server_session(rows[0]) if rows else get_server_session(raw_sid, include_inactive=True)
        return raw_sid, rec

    with conn() as c:
        c.execute(
            "insert into sessions(sid_hash, user_id, storage_owner, provider, github_connected, github_data, github_token_enc, expires_at, revoked_at, created_at, updated_at) "
            "values(?,?,?,?,?,?,?,?,?,?,?)",
            (
                sid_hash,
                user_id,
                storage_owner,
                provider,
                1 if has_gh else 0,
                json.dumps(safe_gh_meta) if safe_gh_meta is not None else None,
                github_token_enc if has_gh else None,
                exp_ts,
                None,
                now_iso,
                now_iso,
            ),
        )
    return raw_sid, get_server_session(raw_sid, include_inactive=True)


def get_server_session(raw_sid: str, include_inactive: bool = False) -> dict | None:
    if not raw_sid or not isinstance(raw_sid, str):
        return None
    sid_hash = hash_session_id(raw_sid)
    now_ts = time.time()

    if remote():
        rows = _sup(
            "radar_sessions",
            "GET",
            params={"sid_hash": f"eq.{sid_hash}", "select": "*"},
        )
        rec = _row_to_server_session(rows[0]) if rows else None
    else:
        with conn() as c:
            row = c.execute(
                "select sid_hash, user_id, storage_owner, provider, github_connected, github_data, github_token_enc, expires_at, revoked_at, created_at, updated_at "
                "from sessions where sid_hash=?",
                (sid_hash,),
            ).fetchone()
            rec = _row_to_server_session(row)

    if not rec:
        return None
    if include_inactive:
        return rec
    if rec.get("revoked_at") is not None or float(rec.get("expires_at", 0)) <= now_ts:
        return None
    return rec


def revoke_server_session(raw_sid: str | None) -> bool:
    """Atomically revoke an active session; returns True only if this call revoked it."""
    if not raw_sid or not isinstance(raw_sid, str):
        return False
    sid_hash = hash_session_id(raw_sid)
    now_ts = time.time()
    now_iso = _now_iso()

    if remote():
        patched = _sup(
            "radar_sessions",
            "PATCH",
            params={"sid_hash": f"eq.{sid_hash}", "revoked_at": "is.null"},
            body={"revoked_at": now_ts, "updated_at": now_iso},
        )
        return bool(patched)

    with conn() as c:
        cur = c.execute(
            "update sessions set revoked_at=?, updated_at=? where sid_hash=? and revoked_at is null",
            (now_ts, now_iso, sid_hash),
        )
        return cur.rowcount == 1


def revoke_all_user_sessions(user_id: str | None) -> None:
    if not user_id:
        return
    now_ts = time.time()
    now_iso = _now_iso()

    if remote():
        _sup(
            "radar_sessions",
            "PATCH",
            params={"user_id": f"eq.{user_id}", "revoked_at": "is.null"},
            body={"revoked_at": now_ts, "updated_at": now_iso},
        )
        return

    with conn() as c:
        c.execute(
            "update sessions set revoked_at=?, updated_at=? where user_id=? and revoked_at is null",
            (now_ts, now_iso, user_id),
        )


def set_server_session_expiry(raw_sid: str, expires_at: float) -> None:
    """Update session expiration timestamp (used in expiry tests)."""
    sid_hash = hash_session_id(raw_sid)
    now_iso = _now_iso()
    if remote():
        _sup(
            "radar_sessions",
            "PATCH",
            params={"sid_hash": f"eq.{sid_hash}"},
            body={"expires_at": float(expires_at), "updated_at": now_iso},
        )
        return
    with conn() as c:
        c.execute(
            "update sessions set expires_at=?, updated_at=? where sid_hash=?",
            (float(expires_at), now_iso, sid_hash),
        )
