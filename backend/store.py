import datetime
import json
import os
import sqlite3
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


def remote():
    return bool(os.getenv("SUPABASE_URL") and os.getenv("SUPABASE_SERVICE_ROLE_KEY"))


def _sup(table, method, params=None, body=None):
    key = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
    base = os.environ["SUPABASE_URL"].rstrip("/") + f"/rest/v1/{table}"
    headers = {
        "apikey": key,
        "Authorization": "Bearer " + key,
        "Prefer": "resolution=merge-duplicates,return=representation",
    }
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
