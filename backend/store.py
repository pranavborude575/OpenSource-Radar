import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import httpx

DB = Path(__file__).with_name("radar.db")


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
        {"owner": f"eq.{user}", "select": "issue", "order": "saved_at.desc"}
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


def saved(user):
    if remote():
        return [x["issue"] for x in sup("GET", user)]
    with conn() as c:
        return [
            json.loads(x[0])
            for x in c.execute("select issue from saved where owner=?", (user,))
        ]


def save(user, issue):
    if remote():
        sup("POST", user, {"owner": user, "issue_id": str(issue["id"]), "issue": issue})
    else:
        with conn() as c:
            c.execute(
                "insert or replace into saved(owner, issue_id, issue) values(?,?,?)",
                (user, str(issue["id"]), json.dumps(issue)),
            )
    return issue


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
        data["updated_at"] = row[1]
        return data


def save_plan(user, repo, number, plan_data):
    if remote():
        rows = _sup(
            "radar_plans",
            "POST",
            params={"on_conflict": "owner,repo,number"},
            body={
                "owner": user,
                "repo": repo,
                "number": int(number),
                "plan_data": plan_data,
            },
        )
        out = dict(plan_data)
        if rows:
            out["updated_at"] = rows[0].get("updated_at")
        return out
    with conn() as c:
        c.execute(
            "insert or replace into plans(owner, repo, number, plan_data, updated_at) "
            "values(?,?,?,?,current_timestamp)",
            (user, repo, int(number), json.dumps(plan_data)),
        )
    return get_plan(user, repo, number)
