import asyncio
import datetime
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import agent
import github_api
import main
import store
import worker
from github_api import (
    TYPES,
    clear_cache,
    safe_branch,
    safe_file_path,
    safe_owner,
    safe_repo,
    score,
    score_breakdown,
    suggest_files_from_tree,
    summarize,
)
from gsoc import ORGS, membership
from main import Readiness, app, create_app, readiness, resolve_session_secret


@pytest.fixture(autouse=True)
def _isolate_radar_test_env(tmp_path, monkeypatch):
    for var in (
        "SUPABASE_URL",
        "SUPABASE_SERVICE_ROLE_KEY",
        "SUPABASE_SECRET_KEY",
        "EMAIL_PROVIDER",
        "RESEND_API_KEY",
        "RESEND_FROM",
        "SMTP_HOST",
        "SMTP_FROM",
        "SMTP_USER",
        "SMTP_PASSWORD",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(store, "DB", tmp_path / "isolated_test_radar.db")
    main.oauth_transactions.clear()
    main.auth_limiter.clear()
    clear_cache()


def _with_csrf(client: TestClient) -> str:
    csrf = client.get("/api/me").json()["csrf_token"]
    client.headers.update({"X-CSRF-Token": csrf})
    return csrf


def _make_authenticated_client(
    app_instance=None,
    email: str = "tester@example.com",
    full_name: str = "Test Contributor",
    password: str = "StrongPass9!",
) -> TestClient:
    cl = TestClient(app_instance or app)
    existing = store.get_user_by_email(email)
    if not existing:
        pw_hash = main.PASSWORD_HASHER.hash(password)
        u = store.create_email_user(full_name, email, pw_hash)
        store.mark_user_email_verified(u["id"])
    _with_csrf(cl)
    res = cl.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    _with_csrf(cl)
    return cl


def test_score_penalizes_assigned():
    x = {"labels": [{"name": "help wanted"}], "body": "report", "assignees": []}
    assert score(x) > score(dict(x, assignees=[{"login": "a"}]))


def test_verified_years():
    assert membership("django", 2026)
    assert membership("django", 2027) is None


def test_repo_validation():
    assert safe_repo("django/django") == "django/django"
    with pytest.raises(HTTPException):
        safe_repo("../bad/repo")
    with pytest.raises(HTTPException):
        safe_owner("bad/owner")
    with pytest.raises(HTTPException):
        safe_branch("feat..main")
    assert safe_branch("fix/issue-123") == "fix/issue-123"


def test_readiness_never_ready_without_checks():
    assert not readiness(Readiness())["ready"]
    assert (
        readiness(
            Readiness(
                policy=True,
                duplicate_checked=True,
                tests=True,
                lint=True,
                diff_reviewed=True,
                focused=True,
            )
        )["score"]
        == 100
    )


def test_catalog_has_all_8_types_and_no_2027_orgs():
    assert len(TYPES) == 8
    client = _make_authenticated_client()
    res = client.get("/api/catalog")
    assert res.status_code == 200
    data = res.json()
    assert len(data["types"]) == 8
    assert 2027 not in data["years"]
    assert 2027 in data["gsoc_unannounced_years"]
    for org in ORGS:
        assert 2027 not in org["years"]


def test_discover_gsoc_2027_returns_empty_and_disclaimer():
    client = _make_authenticated_client()
    res = client.get("/api/discover", params={"mode": "gsoc", "year": 2027})
    assert res.status_code == 200
    data = res.json()
    assert data["items"] == []
    assert data["total"] == 0
    assert "2027" in data["note"]


def test_discover_validates_filters():
    client = _make_authenticated_client()
    assert client.get("/api/discover", params={"kind": "InvalidType"}).status_code == 400
    assert client.get("/api/discover", params={"language": "Brainfuck"}).status_code == 400
    assert client.get("/api/discover", params={"difficulty": "Impossible"}).status_code == 400
    assert client.get("/api/discover", params={"mode": "secret"}).status_code == 400


def test_discover_constructs_github_query_for_all_8_types(monkeypatch):
    clear_cache()
    captured = {}

    async def fake_gh(path, token=None, **kwargs):
        captured["path"] = path
        captured["params"] = kwargs.get("params", {})
        return {
            "total_count": 1,
            "items": [
                {
                    "id": 101,
                    "repository_url": "https://api.github.com/repos/django/django",
                    "number": 42,
                    "title": "Sample bug fix",
                    "html_url": "https://github.com/django/django/issues/42",
                    "labels": [{"name": "bug"}, {"name": "good first issue"}],
                    "assignees": [],
                    "comments": 2,
                    "updated_at": "2026-12-20T00:00:00Z",
                    "body": "Repro details",
                }
            ],
        }

    monkeypatch.setattr(github_api, "gh", fake_gh)
    for kind, label in TYPES.items():
        res = asyncio.run(
            github_api.discover(kind, "Python", "Beginner", "gsoc", 2026, "orm query")
        )
        assert res["total"] == 1
        assert f'label:"{label}"' in captured["params"]["q"]
        assert 'language:"Python"' in captured["params"]["q"]
        assert 'label:"good first issue"' in captured["params"]["q"]
        assert "org:django" in captured["params"]["q"]
        assert res["items"][0]["gsoc"]["owner"] == "django"


def test_analyze_handles_none_fields_and_search_429_fallback(monkeypatch):
    clear_cache()

    async def fake_gh(path, token=None, **kwargs):
        if path == "/repos/django/django/issues/7":
            return {
                "id": 7,
                "number": 7,
                "title": "Fix docs",
                "body": None,
                "html_url": "https://github.com/django/django/issues/7",
                "state": "open",
                "user": None,
                "updated_at": "2026-12-20T00:00:00Z",
                "comments": 1,
                "labels": [{"name": "documentation"}],
                "assignees": [],
            }
        if path == "/repos/django/django":
            return {
                "private": False,
                "visibility": "public",
                "default_branch": "main",
                "stargazers_count": 100,
                "language": "Python",
                "license": {"spdx_id": "BSD-3-Clause"},
            }
        if path == "/repos/django/django/issues/7/comments":
            return [{"user": None, "body": None, "html_url": "https://github.com/django/django/issues/7#c1"}]
        if path == "/repos/django/django/issues/7/timeline":
            return [
                {"source": None},
                {
                    "source": {
                        "issue": {
                            "number": 88,
                            "title": "Fix #7",
                            "html_url": "https://github.com/django/django/pull/88",
                            "state": "open",
                            "pull_request": {"url": "..."},
                        }
                    }
                },
            ]
        if path == "/search/issues":
            raise HTTPException(429, "Rate limit")
        if path == "/repos/django/django/pulls":
            return [
                {
                    "number": 89,
                    "title": "Alternative fix for #7",
                    "body": "Closes #7",
                    "html_url": "https://github.com/django/django/pull/89",
                }
            ]
        if "/contents/" in path:
            raise HTTPException(404, "Not found")
        if path == "/repos/django/django/git/trees/main":
            raise HTTPException(429, "Tree rate limit")
        raise AssertionError(f"Unexpected path: {path}")

    monkeypatch.setattr(github_api, "gh", fake_gh)
    data = asyncio.run(github_api.analyze("django/django", 7))
    assert data["author"] == "ghost"
    assert data["comments"][0]["author"] == "ghost"
    assert len(data["duplicate_prs"]) == 2
    assert data["tree_status"] == "rate_limited"
    assert data["checks"]["duplicate_prs"] == "risk_found"
    assert data["checks"]["guidelines"] == "missing_not_found"
    assert data["checks"]["maintainer_approval"] == "unverified"
    assert any("rate limit" in w.lower() for w in data["warnings"])
    assert any("policy documentation" in w.lower() or "contributing" in w.lower() for w in data["warnings"])
    assert data["eligibility"]["status"] == "blocked"


def test_store_saved_and_plans_sqlite(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    monkeypatch.setattr(store, "DB", tmp_path / "test_radar.db")

    client = _make_authenticated_client()
    issue = {
        "id": 999,
        "repo": "django/django",
        "number": 999,
        "title": "Test saved issue",
        "url": "https://github.com/django/django/issues/999",
    }
    assert client.get("/api/saved").json() == []
    post_res = client.post("/api/saved", json=issue)
    assert post_res.status_code == 200
    assert len(client.get("/api/saved").json()) == 1

    plan_res = client.post(
        "/api/plans/django/django/999",
        json={
            "mode": "manual",
            "plan_text": "1. Reproduce\n2. Add test",
            "target_paths": ["django/db/models/query.py"],
            "pr_title": "Refs #999: fix query",
            "pr_body": "Details",
            "fork_owner": "alice",
            "branch": "fix/999",
            "readiness": {"policy": True},
        },
    )
    assert plan_res.status_code == 200
    loaded = client.get("/api/plans/django/django/999").json()
    assert loaded["found"] is True
    assert loaded["plan"]["branch"] == "fix/999"

    del_res = client.delete("/api/saved/999")
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] is True
    assert client.get("/api/saved").json() == []


def test_plan_safety_gates_and_checklist_fallback(monkeypatch):
    client = _make_authenticated_client()
    # Missing policy_reviewed -> 400
    assert (
        client.post("/api/plan", json={"repo": "django/django", "number": 1, "policy_reviewed": False}).status_code
        == 400
    )

    async def fake_public_gh(path, token=None, **kwargs):
        if path == "/repos/django/django":
            return {"private": False, "visibility": "public", "default_branch": "main"}
        raise AssertionError(f"Unexpected path: {path}")

    monkeypatch.setattr(main, "gh", fake_public_gh)

    # Missing guidelines -> 409
    async def fake_no_guide(repo, number, tok=None):
        return {
            "repo": repo,
            "number": number,
            "state": "open",
            "assigned": False,
            "duplicate_prs": [],
            "guidelines": None,
        }

    monkeypatch.setattr(main, "analyze", fake_no_guide)
    assert (
        client.post("/api/plan", json={"repo": "django/django", "number": 1, "policy_reviewed": True}).status_code
        == 409
    )

    # Eligible issue without GEMINI_API_KEY -> checklist mode
    async def fake_eligible(repo, number, tok=None):
        return {
            "repo": repo,
            "number": number,
            "state": "open",
            "assigned": False,
            "duplicate_prs": [],
            "guidelines": {"path": "CONTRIBUTING.md", "url": "https://github.com/...", "text": "Be nice"},
        }

    monkeypatch.setattr(main, "analyze", fake_eligible)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    res = client.post("/api/plan", json={"repo": "django/django", "number": 1, "policy_reviewed": True})
    assert res.status_code == 200
    assert res.json()["mode"] == "checklist"


def test_agent_gemini_error_falls_back_cleanly(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-invalid-key")

    def boom(*args, **kwargs):
        raise RuntimeError("API error")

    monkeypatch.setattr(agent.genai, "Client", boom)
    out = agent.prepare({"title": "Issue"}, {})
    assert out["mode"] == "checklist"
    assert "warning" in out


def test_compare_url_requires_readiness_and_explicit_approval():
    client = _make_authenticated_client()
    base_payload = {
        "repo": "django/django",
        "default_branch": "main",
        "fork_owner": "alice",
        "branch": "fix/issue-123",
        "title": "Fix #123",
        "body": "Summary",
        "readiness": {
            "policy": True,
            "duplicate_checked": True,
            "tests": True,
            "lint": True,
            "diff_reviewed": True,
            "focused": False,
        },
        "explicit_approval": True,
    }
    # Incomplete readiness -> 400
    assert client.post("/api/compare-url", json=base_payload).status_code == 400

    # Complete readiness without explicit approval -> 400
    base_payload["readiness"]["focused"] = True
    base_payload["explicit_approval"] = False
    assert client.post("/api/compare-url", json=base_payload).status_code == 400

    # Complete readiness + explicit approval -> safe compare URL, never auto-submitted
    base_payload["explicit_approval"] = True
    res = client.post("/api/compare-url", json=base_payload)
    assert res.status_code == 200
    body = res.json()
    assert body["auto_submitted"] is False
    assert body["requires_human_action"] is True
    assert body["compare_url"].startswith(
        "https://github.com/django/django/compare/main...alice:fix/issue-123?"
    )


def test_reviews_endpoint_includes_reviews_and_comments(monkeypatch):
    async def fake_gh(path, token=None, **kwargs):
        if path == "/repos/wagtail/wagtail":
            return {"private": False, "visibility": "public", "default_branch": "main"}
        if path == "/repos/wagtail/wagtail/pulls/10":
            return {
                "title": "Improve docs",
                "html_url": "https://github.com/wagtail/wagtail/pull/10",
                "user": {"login": "bob"},
                "draft": False,
                "updated_at": "2026-12-20T00:00:00Z",
                "additions": 12,
                "deletions": 3,
                "changed_files": 2,
                "merged": False,
                "state": "open",
            }
        if path.endswith("/reviews"):
            return [
                {
                    "user": {"login": "maintainer"},
                    "state": "CHANGES_REQUESTED",
                    "body": "Please add a test",
                    "submitted_at": "2026-12-21T00:00:00Z",
                    "html_url": "https://github.com/wagtail/wagtail/pull/10#pullrequestreview-1",
                }
            ]
        if path.endswith("/pulls/10/comments"):
            return [
                {
                    "user": {"login": "maintainer"},
                    "path": "docs/index.md",
                    "line": 14,
                    "body": "Typo here",
                    "html_url": "https://github.com/wagtail/wagtail/pull/10#discussion_r1",
                }
            ]
        if path.endswith("/issues/10/comments"):
            return [
                {
                    "user": None,
                    "body": "Thanks for opening!",
                    "html_url": "https://github.com/wagtail/wagtail/pull/10#issuecomment-1",
                }
            ]
        raise AssertionError(f"Unexpected path: {path}")

    monkeypatch.setattr(main, "gh", fake_gh)
    client = _make_authenticated_client()
    res = client.get("/api/reviews/wagtail/wagtail/10")
    assert res.status_code == 200
    data = res.json()
    assert data["state"] == "open"
    assert data["reviews"][0]["state"] == "CHANGES_REQUESTED"
    assert data["review_comments"][0]["path"] == "docs/index.md"
    assert data["issue_comments"][0]["author"] == "ghost"


def test_oauth_callback_denial_and_unconfigured_login(monkeypatch):
    client = TestClient(app)
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("GITHUB_CLIENT_ID", raising=False)
    monkeypatch.delenv("GITHUB_CLIENT_SECRET", raising=False)

    assert client.get("/api/auth/google").status_code == 503
    # GitHub linking requires an active Google session first
    assert client.get("/api/auth/github").status_code == 401

    res = client.get("/api/auth/callback", params={"error": "access_denied"}, follow_redirects=False)
    assert res.status_code in (302, 307)
    assert "auth_error=access_denied" in res.headers["location"]

    res_g = client.get("/api/auth/google/callback", params={"error": "access_denied"}, follow_redirects=False)
    assert res_g.status_code in (302, 307)
    assert "auth_error=access_denied" in res_g.headers["location"]


def test_files_endpoint_filters_blobs(monkeypatch):
    clear_cache()

    async def fake_gh(path, token=None, **kwargs):
        if path == "/repos/django/django":
            return {"private": False, "visibility": "public", "default_branch": "main"}
        if path == "/repos/django/django/git/trees/main":
            return {
                "truncated": False,
                "tree": [
                    {"type": "tree", "path": "django"},
                    {"type": "blob", "path": "django/db/models/query.py"},
                    {"type": "blob", "path": "README.md"},
                ],
            }
        raise AssertionError(f"Unexpected path: {path}")

    monkeypatch.setattr(github_api, "gh", fake_gh)
    client = _make_authenticated_client()
    res = client.get("/api/files/django/django", params={"q": "query"})
    assert res.status_code == 200
    assert res.json()["files"] == ["django/db/models/query.py"]


def test_worker_discover_matches_task():
    with patch.object(
        worker,
        "discover",
        new=AsyncMock(return_value={"items": [{"id": 1}], "total": 1}),
    ) as mock_discover:
        out = worker.discover_matches({"kind": "Bug Fix", "language": "Python", "mode": "gsoc", "year": 2026})
        assert out["total"] == 1
        mock_discover.assert_awaited_once_with("Bug Fix", "Python", "All", "gsoc", 2026, "")


def test_health_exposes_oauth_setup_metadata_without_secrets(monkeypatch):
    monkeypatch.delenv("GITHUB_CLIENT_ID", raising=False)
    monkeypatch.delenv("GITHUB_CLIENT_SECRET", raising=False)
    client = TestClient(app)
    res = client.get("/api/health")
    assert res.status_code == 200
    data = res.json()
    assert data["github_oauth"] is False
    assert data["oauth_callback_url"].endswith("/api/auth/callback")
    assert "GITHUB_CLIENT_ID" in data["oauth_required_env"]
    assert "GITHUB_CLIENT_SECRET" in data["oauth_required_env"]


@pytest.mark.parametrize("total", [57, 100, 157, 1152])
def test_public_pr_counts_cover_more_than_the_recent_list(monkeypatch, total):
    # Recent PRs are all open. Merged and closed PRs fall outside both UI lists.
    states = ["open"] * 33 + ["merged"] * 19 + ["closed"] * (total - 52)
    session = {"owner": "test", "github": {"login": "demo", "token": "fixture"}}
    monkeypatch.setattr(main, "_active_session", lambda _: session)
    searches = []

    async def fake_gh(path, token=None, method="GET", params=None, **kwargs):
        assert token == "fixture" and method == "GET"
        if path == "/user":
            return {"login": "demo"}
        if path == "/users/demo/repos":
            return []
        assert path == "/search/issues"
        if "is:issue" in params["q"]:
            return {"items": []}
        base = "is:pr is:public author:demo"
        assert params["q"].startswith(base)
        qualifier = params["q"][len(base):].strip()
        searches.append(qualifier)
        if qualifier:
            state = {"is:open": "open", "is:merged": "merged", "is:closed is:unmerged": "closed"}[qualifier]
            assert params["per_page"] == 1
            return {"total_count": states.count(state), "incomplete_results": False}
        assert params["sort"] == "updated"
        items = [
            {
                "title": f"Change {n}", "number": n, "updated_at": "2026-12-20T00:00:00Z",
                "html_url": f"https://github.com/demo/project/pull/{n}",
                "repository_url": "https://api.github.com/repos/demo/project",
                "state": "open" if state == "open" else "closed",
                "pull_request": {"merged_at": "2026-12-19T00:00:00Z" if state == "merged" else None},
            }
            for n, state in enumerate(states[:params["per_page"]], 1)
        ]
        return {"total_count": total, "items": items, "incomplete_results": False}

    monkeypatch.setattr(main, "gh", fake_gh)
    client = TestClient(app)
    for endpoint, key, limit in [
        ("/api/contributions", "items", 30),
        ("/api/github/overview", "prs", 20),
        ("/api/contributions/public?username=demo", "items", 30),
    ]:
        searches.clear()
        result = client.get(endpoint).json()
        assert result["counts"] == {"open": 33, "merged": 19, "closed": total - 52}
        assert result["total"] == total
        assert result["counts_partial"] is False
        assert [p["number"] for p in result[key]] == list(range(1, limit + 1))
        assert len(searches) == (1 if total <= 100 else 4)


@pytest.mark.parametrize("problem", ["limited", "incomplete", "inconsistent", "partial_page", "unauthorized", "stale"])
def test_pr_search_never_presents_a_partial_breakdown_as_global(monkeypatch, problem):
    session = {"owner": "test", "github": {"login": "demo", "token": "fixture"}}
    monkeypatch.setattr(main, "_active_session", lambda _: session)

    async def fake_gh(path, token, params, **kwargs):
        if params["per_page"] == 1:
            if problem == "limited":
                raise HTTPException(429, "Rate limited")
            if problem == "unauthorized":
                raise HTTPException(401, "Token revoked")
            if problem == "stale":
                # These sum to 152 but contradict the 31 open PRs in the first page.
                return {"total_count": 30 if "is:open" in params["q"] else 61}
            return {"total_count": 40, "incomplete_results": problem == "incomplete"}
        return {
            "total_count": 152,
            "incomplete_results": problem == "partial_page",
            "items": [{
                "title": "Fix", "number": n, "updated_at": "2026-12-20T00:00:00Z",
                "html_url": f"https://github.com/demo/project/pull/{n}",
                "repository_url": "https://api.github.com/repos/demo/project",
                "state": "open",
            } for n in range(1, 32)],
        }

    monkeypatch.setattr(main, "gh", fake_gh)
    response = TestClient(app).get("/api/contributions")
    if problem == "unauthorized":
        assert response.status_code == 401
        return
    assert response.status_code == 200
    result = response.json()
    assert result["counts_partial"] is True
    assert result["total"] == (None if problem == "partial_page" else 152)
    assert result["counts"] == {"open": 30, "merged": 0, "closed": 0}
    assert len(result["items"]) == 30


@pytest.mark.parametrize("total", [None, True, "1", 0])
def test_invalid_search_totals_cannot_confirm_a_one_item_page(total):
    assert main._complete_pr_total({"total_count": total, "items": [{}]}) is None


def test_public_contributions_lookup_without_impersonation(monkeypatch):
    captured = {}

    async def fake_gh(path, token=None, **kwargs):
        captured["path"] = path
        captured["params"] = kwargs.get("params", {})
        if "author:missinguser42" in captured["params"].get("q", ""):
            raise HTTPException(422, "Unprocessable Entity")
        return {
            "items": [
                {
                    "title": "Docs typo fix",
                    "html_url": "https://github.com/django/django/pull/55",
                    "repository_url": "https://api.github.com/repos/django/django",
                    "state": "closed",
                    "pull_request": {"merged_at": "2026-12-20T00:00:00Z"},
                    "draft": False,
                    "number": 55,
                    "updated_at": "2026-12-20T00:00:00Z",
                }
            ]
        }

    monkeypatch.setattr(main, "gh", fake_gh)
    client = _make_authenticated_client()

    res = client.get("/api/contributions/public", params={"username": "octocat"})
    assert res.status_code == 200
    data = res.json()
    assert data["mode"] == "public_lookup"
    assert data["authenticated"] is False
    assert data["username"] == "octocat"
    assert "is:pr is:public author:octocat" in captured["params"]["q"]
    assert data["counts"]["merged"] == 1
    assert data["total"] is None and data["counts_partial"] is True

    # Invalid username -> 400
    assert client.get("/api/contributions/public", params={"username": "bad/user"}).status_code == 400
    # Unsearchable/nonexistent user -> 404
    assert client.get("/api/contributions/public", params={"username": "missinguser42"}).status_code == 404


def test_discover_excludes_automated_maintenance_dashboards(monkeypatch):
    clear_cache()

    async def fake_gh(path, token=None, **kwargs):
        return {
            "total_count": 4,
            "items": [
                {
                    "id": 1,
                    "repository_url": "https://api.github.com/repos/apache/jmeter",
                    "number": 5823,
                    "title": "Dependency Dashboard",
                    "user": {"login": "forking-renovate[bot]", "type": "Bot"},
                    "html_url": "https://github.com/apache/jmeter/issues/5823",
                    "labels": [],
                    "assignees": [],
                    "comments": 0,
                    "updated_at": "2026-12-24T00:00:00Z",
                    "body": "This issue lists Renovate updates and detected dependencies.",
                },
                {
                    "id": 2,
                    "repository_url": "https://api.github.com/repos/apache/grails-core",
                    "number": 16030,
                    "title": "Test Dashboard",
                    "user": {"login": "testlens-app[bot]", "type": "Bot"},
                    "html_url": "https://github.com/apache/grails-core/issues/16030",
                    "labels": [],
                    "assignees": [],
                    "comments": 0,
                    "updated_at": "2026-12-24T00:00:00Z",
                    "body": "## Flaky tests (last 30 days)",
                },
                {
                    "id": 3,
                    "repository_url": "https://api.github.com/repos/apache/superset",
                    "number": 999,
                    "title": "chore(deps): bump lodash from 4.17.20 to 4.17.21",
                    "user": {"login": "dependabot[bot]", "type": "Bot"},
                    "html_url": "https://github.com/apache/superset/issues/999",
                    "labels": [{"name": "dependencies"}],
                    "assignees": [],
                    "comments": 0,
                    "updated_at": "2026-12-24T00:00:00Z",
                    "body": "Bumps lodash.",
                },
                {
                    "id": 4,
                    "repository_url": "https://api.github.com/repos/django/django",
                    "number": 123,
                    "title": "Fix QuerySet.explain() error message",
                    "user": {"login": "contributor", "type": "User"},
                    "html_url": "https://github.com/django/django/issues/123",
                    "labels": [{"name": "bug"}],
                    "assignees": [],
                    "comments": 1,
                    "updated_at": "2026-12-24T00:00:00Z",
                    "body": "Detailed reproduction steps.",
                },
            ],
        }

    monkeypatch.setattr(github_api, "gh", fake_gh)
    res = asyncio.run(github_api.discover("All", "All", "All", "gsoc", 2026, ""))
    assert res["filtered_automated"] == 3
    assert [item["number"] for item in res["items"]] == [123]
    assert score(
        {
            "title": "Dependency Dashboard",
            "user": {"login": "renovate[bot]", "type": "Bot"},
            "labels": [],
            "body": "Renovate updates",
        }
    ) < 20


def test_gsoc_distinguishes_ordinary_org_repos_from_listed_projects():
    listed = membership("django", 2026, repo="django/django")
    ordinary_django = membership("django", 2026, repo="django/djangoproject.com")
    ordinary_apache = membership("apache", 2026, repo="apache/jmeter")
    mesa_listed = membership("mesa", 2026, repo="mesa/mesa")

    assert listed["is_listed_project"] is True
    assert listed["match_type"] == "listed_project"
    assert ordinary_django["is_listed_project"] is False
    assert ordinary_django["match_type"] == "org_repo"
    assert ordinary_apache["is_listed_project"] is False
    assert ordinary_apache["match_type"] == "org_repo"
    assert mesa_listed["is_listed_project"] is True


def test_explainable_score_reasons_and_stale_risk_filtering(monkeypatch):
    clear_cache()
    now = datetime.datetime.now(datetime.timezone.utc)
    recent_iso = (now - datetime.timedelta(days=3)).isoformat()
    old_iso = (now - datetime.timedelta(days=400)).isoformat()

    async def fake_gh(path, token=None, **kwargs):
        return {
            "total_count": 3,
            "items": [
                {
                    "id": 10,
                    "repository_url": "https://api.github.com/repos/django/django",
                    "number": 10,
                    "title": "Stale high-discussion issue",
                    "user": {"login": "alice", "type": "User"},
                    "html_url": "https://github.com/django/django/issues/10",
                    "labels": [{"name": "bug"}],
                    "assignees": [],
                    "comments": 20,
                    "created_at": old_iso,
                    "updated_at": old_iso,
                    "body": "Old detailed report.",
                },
                {
                    "id": 11,
                    "repository_url": "https://api.github.com/repos/django/django",
                    "number": 11,
                    "title": "Fresh beginner issue",
                    "user": {"login": "bob", "type": "User"},
                    "html_url": "https://github.com/django/django/issues/11",
                    "labels": [{"name": "good first issue"}, {"name": "help wanted"}],
                    "assignees": [],
                    "comments": 1,
                    "created_at": recent_iso,
                    "updated_at": recent_iso,
                    "body": "Repro steps clearly explained here.",
                },
            ],
        }

    monkeypatch.setattr(github_api, "gh", fake_gh)

    all_res = asyncio.run(github_api.discover("All", "All", "All", "general", 2026, ""))
    assert len(all_res["items"]) == 2
    fresh = all_res["items"][0]
    stale = all_res["items"][1]
    assert fresh["id"] == 11 and fresh["score"] > stale["score"]
    assert any(r["label"] == "good first issue" for r in fresh["score_reasons"])
    assert any(r["label"] == "Recently active" for r in fresh["score_reasons"])
    assert fresh["checks"]["duplicate_prs"] == "not_checked"
    assert fresh["checks"]["maintainer_approval"] == "unverified"
    assert stale["is_stale"] is True
    assert any("Stale" in r["label"] for r in stale["score_reasons"])

    filtered = asyncio.run(
        github_api.discover(
            "All",
            "All",
            "All",
            "general",
            2026,
            "",
            sort_by="comments_asc",
            hide_stale=True,
            hide_risky=True,
        )
    )
    assert filtered["filtered_stale_or_risky"] == 1
    assert [x["id"] for x in filtered["items"]] == [11]


def test_suggest_files_and_path_validation(monkeypatch):
    clear_cache()

    with pytest.raises(HTTPException):
        safe_file_path("../secret.txt")
    with pytest.raises(HTTPException):
        safe_file_path("src\\main.py")
    with pytest.raises(HTTPException):
        safe_file_path("/etc/passwd")
    assert safe_file_path("django/db/models/query.py") == "django/db/models/query.py"

    suggestions = suggest_files_from_tree(
        "django/django",
        "main",
        "Fix QuerySet slicing bug in query.py",
        "Calling `QuerySet.explain()` after slicing fails in `django/db/models/query.py`.",
        [
            "django/db/models/query.py",
            "tests/queries/test_query.py",
            "docs/topics/db/queries.txt",
            "assets/logo.png",
            "django/core/handlers/base.py",
        ],
    )
    paths = [s["path"] for s in suggestions]
    assert "django/db/models/query.py" in paths
    assert "tests/queries/test_query.py" in paths
    assert "assets/logo.png" not in paths
    q_entry = next(s for s in suggestions if s["path"] == "django/db/models/query.py")
    assert q_entry["role"] == "source"
    assert q_entry["github_url"] == "https://github.com/django/django/blob/main/django/db/models/query.py"
    assert q_entry["reasons"]
    t_entry = next(s for s in suggestions if s["path"] == "tests/queries/test_query.py")
    assert t_entry["role"] == "test"


def test_grounded_plan_and_unexecuted_draft_patch(monkeypatch):
    async def fake_eligible(repo, number, tok=None):
        return {
            "repo": repo,
            "number": number,
            "title": "Fix QuerySet error",
            "default_branch": "main",
            "language": "Python",
            "state": "open",
            "assigned": False,
            "duplicate_prs": [],
            "ai_policy_warning": True,
            "warnings": ["Guidelines mention AI; review the exact policy before assisted work."],
            "suggested_files": [
                {"path": "django/db/models/query.py", "role": "source"},
                {"path": "tests/queries/test_query.py", "role": "test"},
            ],
            "guidelines": {"path": "CONTRIBUTING.md", "url": "https://github.com/...", "text": "Run runtests.py"},
        }

    async def fake_gh(path, token=None, **kwargs):
        if path == "/repos/django/django":
            return {"private": False, "visibility": "public", "default_branch": "main"}
        return {
            "type": "file",
            "size": 120,
            "content": "ZGVmIGZpeCgpOgogICAgcGFzcwo=",
        }

    monkeypatch.setattr(main, "analyze", fake_eligible)
    monkeypatch.setattr(main, "gh", fake_gh)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    client = _make_authenticated_client()
    bad = client.post(
        "/api/plan",
        json={"repo": "django/django", "number": 1, "paths": ["../bad.py"], "policy_reviewed": True},
    )
    assert bad.status_code == 400

    res = client.post(
        "/api/plan",
        json={
            "repo": "django/django",
            "number": 1,
            "paths": ["django/db/models/query.py"],
            "policy_reviewed": True,
            "include_draft_patch": True,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["mode"] == "checklist"
    assert body["patch_status"] == "unexecuted_draft_only"
    assert "UNEXECUTED DRAFT" in body["draft_patch"]
    assert "tests/queries/test_query.py" in body["test_plan"]
    assert any("AI" in r for r in body["risk_notes"])

    # Gemini response with delimited draft patch
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    class FakeResp:
        text = "## Implementation Plan\nUpdate query.\n===DRAFT_PATCH_START===\n--- a/q.py\n+++ b/q.py\n===DRAFT_PATCH_END==="

    class FakeModels:
        def generate_content(self, **kwargs):
            return FakeResp()

    class FakeClient:
        def __init__(self, api_key=None):
            self.models = FakeModels()

    monkeypatch.setattr(agent.genai, "Client", FakeClient)
    res_g = client.post(
        "/api/plan",
        json={
            "repo": "django/django",
            "number": 1,
            "paths": ["django/db/models/query.py"],
            "policy_reviewed": True,
            "include_draft_patch": True,
        },
    )
    assert res_g.status_code == 200
    g_body = res_g.json()
    assert g_body["mode"] == "gemini"
    assert "UNEXECUTED DRAFT" in g_body["draft_patch"]
    assert "--- a/q.py" in g_body["draft_patch"]
    assert "warning" in g_body


def test_saved_pipeline_stage_and_readiness_evidence_persistence(tmp_path, monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    db_file = tmp_path / "test_v2_radar.db"
    monkeypatch.setattr(store, "DB", db_file)

    # Seed legacy v1 row without stage fields to verify backwards compatibility
    with store.conn() as c:
        legacy_issue = {
            "id": 777,
            "repo": "wagtail/wagtail",
            "number": 777,
            "title": "Legacy saved issue",
            "url": "https://github.com/wagtail/wagtail/issues/777",
        }
        c.execute("insert into saved(owner, issue_id, issue) values(?,?,?)", ("guest:legacy", "777", json.dumps(legacy_issue)))
    legacy_loaded = store.saved("guest:legacy")
    assert legacy_loaded[0]["stage"] == "discovered"
    assert legacy_loaded[0]["saved_at"]

    client = _make_authenticated_client()
    issue = {
        "id": 888,
        "repo": "wagtail/wagtail",
        "number": 888,
        "title": "Pipeline test issue",
        "url": "https://github.com/wagtail/wagtail/issues/888",
    }
    assert client.post("/api/saved", json=issue).status_code == 200
    saved_list = client.get("/api/saved").json()
    assert saved_list[0]["stage"] == "discovered"

    # Update stage via PATCH
    patch_bad = client.patch("/api/saved/888/stage", json={"stage": "invalid_stage"})
    assert patch_bad.status_code == 400
    patch_ok = client.patch("/api/saved/888/stage", json={"stage": "testing"})
    assert patch_ok.status_code == 200
    assert patch_ok.json()["stage"] == "testing"

    # Save plan with readiness evidence & stage="ready" -> syncs saved issue stage
    plan_res = client.post(
        "/api/plans/wagtail/wagtail/888",
        json={
            "mode": "manual",
            "stage": "ready",
            "plan_text": "Step 1",
            "test_plan": "pytest tests/test_ui.py",
            "risk_notes": "Low risk",
            "draft_patch": "# UNEXECUTED DRAFT",
            "target_paths": ["wagtail/admin/views.py"],
            "readiness": {"policy": True, "tests": True},
            "readiness_evidence": {
                "tests": {"note": "pytest tests/test_ui.py -> 12 passed", "updated_at": "2026-12-25T00:00:00Z"}
            },
        },
    )
    assert plan_res.status_code == 200
    loaded_plan = client.get("/api/plans/wagtail/wagtail/888").json()
    assert loaded_plan["plan"]["stage"] == "ready"
    assert loaded_plan["plan"]["readiness_evidence"]["tests"]["note"].startswith("pytest")

    synced_saved = client.get("/api/saved").json()
    assert synced_saved[0]["stage"] == "ready"

    rdy = client.post(
        "/api/readiness",
        json={
            "policy": True,
            "tests": True,
            "evidence": {"tests": {"note": "12 passed", "updated_at": "2026-12-25T00:00:00Z"}},
        },
    )
    assert rdy.status_code == 200
    assert rdy.json()["evidence_count"] == 1


def test_local_session_key_persists_guest_across_restarts(tmp_path, monkeypatch):
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    monkeypatch.setattr(store, "DB", tmp_path / "restart_radar.db")

    key_file = tmp_path / ".radar-session-key"
    app1 = create_app(session_key_path=key_file, secure=False)
    assert key_file.exists()
    first_key = key_file.read_text(encoding="utf-8").strip()
    assert len(first_key) == 64

    client1 = _make_authenticated_client(app1, email="persist@example.com")
    issue = {
        "id": 1001,
        "repo": "django/django",
        "number": 1001,
        "title": "Persist across restart",
        "url": "https://github.com/django/django/issues/1001",
    }
    assert client1.post("/api/saved", json=issue).status_code == 200
    assert client1.patch("/api/saved/1001/stage", json={"stage": "analyzing"}).status_code == 200
    assert (
        client1.post(
            "/api/plans/django/django/1001",
            json={"mode": "manual", "stage": "planned", "plan_text": "Keep me"},
        ).status_code
        == 200
    )

    saved_cookie = client1.cookies.get("session")
    assert saved_cookie

    # Simulated backend restart: new FastAPI/SessionMiddleware app reusing same signing key & SQLite DB
    app2 = create_app(session_key_path=key_file, secure=False)
    assert key_file.read_text(encoding="utf-8").strip() == first_key

    # Existing cookie survives backend restart seamlessly because server session is persisted in SQLite
    client_persisted = TestClient(app2)
    client_persisted.cookies.set("session", saved_cookie)
    assert client_persisted.get("/api/me").json()["authenticated"] is True
    saved_after = client_persisted.get("/api/saved").json()
    assert len(saved_after) == 1
    assert saved_after[0]["id"] == 1001
    assert saved_after[0]["stage"] == "planned"
    assert client_persisted.get("/api/plans/django/django/1001").json()["plan"]["plan_text"] == "Keep me"
    assert client_persisted.get("/api/me").json()["connected"] is False

    # Revoking session invalidates the cookie with explicit X-Radar-Auth-Error: session_expired
    _with_csrf(client_persisted)
    assert client_persisted.post("/api/auth/logout").status_code == 200
    assert client_persisted.get("/api/me").json()["authenticated"] is False
    expired_resp = client_persisted.get("/api/saved")
    assert expired_resp.status_code == 401
    assert expired_resp.headers.get("x-radar-auth-error") == "session_expired"

    # Re-authenticating against persisted SQLite account restores saved issues, pipeline stage, and plans cleanly
    client2 = _make_authenticated_client(app2, email="persist@example.com")
    assert len(client2.get("/api/saved").json()) == 1


def test_session_secret_precedence_and_https_requirement(tmp_path, monkeypatch):
    key_file = tmp_path / ".radar-session-key"
    monkeypatch.setenv("SESSION_SECRET", "configured-explicit-secret-value")

    resolved_http = resolve_session_secret(key_path=key_file, secure=False)
    assert resolved_http == "configured-explicit-secret-value"
    assert not key_file.exists()

    resolved_https = resolve_session_secret(key_path=key_file, secure=True)
    assert resolved_https == "configured-explicit-secret-value"

    monkeypatch.delenv("SESSION_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        resolve_session_secret(key_path=key_file, secure=True)
    assert not key_file.exists()


def test_inaccessible_or_corrupt_session_key_fails_clearly(tmp_path, monkeypatch):
    monkeypatch.delenv("SESSION_SECRET", raising=False)

    missing_dir_key = tmp_path / "missing_dir" / ".radar-session-key"
    with pytest.raises(RuntimeError, match="Unable to initialize local session key"):
        resolve_session_secret(key_path=missing_dir_key, secure=False)

    dir_instead_of_file = tmp_path / "dir_key"
    dir_instead_of_file.mkdir()
    with pytest.raises(RuntimeError, match="is a directory"):
        resolve_session_secret(key_path=dir_instead_of_file, secure=False)

    corrupt_file = tmp_path / "short_key"
    corrupt_file.write_text("too-short", encoding="utf-8")
    with pytest.raises(RuntimeError, match="empty or too short"):
        resolve_session_secret(key_path=corrupt_file, secure=False)


def test_guest_isolation_across_sessions(tmp_path, monkeypatch):
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    monkeypatch.setattr(store, "DB", tmp_path / "iso_radar.db")

    test_app = create_app(session_key_path=tmp_path / ".radar-session-key", secure=False)
    user_a = _make_authenticated_client(test_app, email="alpha@example.com")
    user_b = _make_authenticated_client(test_app, email="beta@example.com")

    issue = {
        "id": 2002,
        "repo": "wagtail/wagtail",
        "number": 2002,
        "title": "User A only",
        "url": "https://github.com/wagtail/wagtail/issues/2002",
    }
    assert user_a.post("/api/saved", json=issue).status_code == 200
    assert (
        user_a.post(
            "/api/plans/wagtail/wagtail/2002",
            json={"mode": "manual", "plan_text": "Private user A plan"},
        ).status_code
        == 200
    )

    assert user_b.get("/api/saved").json() == []
    assert user_b.get("/api/plans/wagtail/wagtail/2002").json()["found"] is False
    assert user_b.patch("/api/saved/2002/stage", json={"stage": "ready"}).status_code == 404
    assert user_b.delete("/api/saved/2002").json()["deleted"] is False

    # Tampered/unauthenticated cookie must get 401 and never expose User A's data
    tampered = TestClient(test_app)
    tampered.cookies.set("session", "forged.invalid.signature")
    assert tampered.get("/api/saved").status_code == 401
    assert len(user_a.get("/api/saved").json()) == 1


def test_gitignore_excludes_local_session_key():
    gitignore = (BACKEND_DIR.parent / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".radar-session-key" in [line.strip() for line in gitignore]


def _make_mock_http_response(status_code: int, payload: dict):
    class FakeResp:
        def __init__(self):
            self.status_code = status_code

        def json(self):
            return payload

    return FakeResp()


def test_google_oidc_login_callback_pkce_nonce_and_session_rotation(tmp_path, monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "google-client-123")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "google-secret-xyz")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    monkeypatch.setattr(store, "DB", tmp_path / "oidc_radar.db")

    app_oidc = create_app(session_key_path=tmp_path / ".radar-session-key", secure=False)
    client = TestClient(app_oidc)
    _with_csrf(client)

    # Unauthenticated client cannot access protected /api/saved -> 401
    assert (
        client.post(
            "/api/saved",
            json={
                "id": 3001,
                "repo": "django/django",
                "number": 3001,
                "title": "Blocked unauth issue",
                "url": "https://github.com/django/django/issues/3001",
            },
        ).status_code
        == 401
    )

    auth_res = client.get("/api/auth/google", follow_redirects=False)
    assert auth_res.status_code in (302, 307)
    loc = auth_res.headers["location"]
    assert loc.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    from urllib.parse import parse_qs, urlparse

    qs = parse_qs(urlparse(loc).query)
    assert qs["code_challenge_method"] == ["S256"]
    assert qs["scope"] == ["openid email profile"]
    state = qs["state"][0]
    nonce = qs["nonce"][0]

    captured_token_post = {}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None, json=None, headers=None):
            captured_token_post["url"] = url
            captured_token_post["data"] = data
            return _make_mock_http_response(200, {"id_token": "mock.jwt.token"})

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeAsyncClient)

    def fake_verify(token_str, req_obj, aud):
        assert token_str == "mock.jwt.token"
        assert aud == "google-client-123"
        return {
            "iss": "https://accounts.google.com",
            "aud": "google-client-123",
            "sub": "google-sub-999",
            "nonce": nonce,
            "email": "pranav@example.com",
            "email_verified": True,
            "name": "Pranav",
            "picture": "https://example.com/pic.png",
        }

    monkeypatch.setattr(main.google_id_token, "verify_oauth2_token", fake_verify)

    cb_res = client.get(
        "/api/auth/google/callback",
        params={"code": "auth-code-1", "state": state},
        follow_redirects=False,
    )
    assert cb_res.status_code in (302, 307)
    assert "code_verifier" in captured_token_post["data"]
    set_cookie_hdr = cb_res.headers.get("set-cookie", "").lower()
    assert "httponly" in set_cookie_hdr

    me_data = client.get("/api/me").json()
    assert me_data["authenticated"] is True
    assert me_data["sub"] == "google-sub-999"
    assert me_data["github_connected"] is False
    assert "token" not in str({k: v for k, v in me_data.items() if k != "csrf_token"}).lower()

    # Identity is keyed by google:<sub> and did NOT inherit or merge guest's saved item #3001
    assert client.get("/api/saved").json() == []

    # State replay must fail (tx popped on first use)
    replay = client.get(
        "/api/auth/google/callback",
        params={"code": "auth-code-1", "state": state},
        follow_redirects=False,
    )
    assert replay.status_code == 400

    # Logout destroys session cleanly (with CSRF token)
    _with_csrf(client)
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/me").json()["authenticated"] is False
    assert client.get("/api/saved").status_code == 401


def test_google_oidc_rejects_bad_state_nonce_issuer_and_expired_session(tmp_path, monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "google-client-123")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "google-secret-xyz")
    app_oidc = create_app(session_key_path=tmp_path / ".radar-session-key", secure=False)
    client = TestClient(app_oidc)

    # Bad state without prior /api/auth/google
    assert client.get("/api/auth/google/callback", params={"code": "x", "state": "bad"}).status_code == 400

    # Start valid auth tx
    loc = client.get("/api/auth/google", follow_redirects=False).headers["location"]
    from urllib.parse import parse_qs, urlparse

    qs = parse_qs(urlparse(loc).query)
    state = qs["state"][0]

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None, json=None, headers=None):
            return _make_mock_http_response(200, {"id_token": "mock.jwt.token"})

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeAsyncClient)

    # Wrong nonce -> 401
    monkeypatch.setattr(
        main.google_id_token,
        "verify_oauth2_token",
        lambda t, r, a: {
            "iss": "https://accounts.google.com",
            "aud": "google-client-123",
            "sub": "sub1",
            "nonce": "wrong-nonce",
        },
    )
    assert client.get("/api/auth/google/callback", params={"code": "c", "state": state}).status_code == 401

    # Wrong issuer -> 401
    loc2 = client.get("/api/auth/google", follow_redirects=False).headers["location"]
    state2 = parse_qs(urlparse(loc2).query)["state"][0]
    nonce2 = parse_qs(urlparse(loc2).query)["nonce"][0]
    monkeypatch.setattr(
        main.google_id_token,
        "verify_oauth2_token",
        lambda t, r, a: {
            "iss": "https://evil.example.com",
            "aud": "google-client-123",
            "sub": "sub1",
            "nonce": nonce2,
        },
    )
    assert client.get("/api/auth/google/callback", params={"code": "c", "state": state2}).status_code == 401

    # Expired server session -> authenticated False and blocks protected routes with session_expired header
    client_exp = TestClient(app_oidc)
    loc3 = client_exp.get("/api/auth/google", follow_redirects=False).headers["location"]
    qs3 = parse_qs(urlparse(loc3).query)
    monkeypatch.setattr(
        main.google_id_token,
        "verify_oauth2_token",
        lambda t, r, a: {
            "iss": "https://accounts.google.com",
            "aud": "google-client-123",
            "sub": "sub-exp",
            "nonce": qs3["nonce"][0],
        },
    )
    client_exp.get("/api/auth/google/callback", params={"code": "c", "state": qs3["state"][0]}, follow_redirects=False)
    assert client_exp.get("/api/me").json()["authenticated"] is True
    # Force session expiration in persisted store
    with store.conn() as c:
        c.execute("update sessions set expires_at=1.0")
    assert client_exp.get("/api/me").json()["authenticated"] is False
    exp_ov = client_exp.get("/api/github/overview")
    assert exp_ov.status_code == 401
    assert exp_ov.headers.get("x-radar-auth-error") == "session_expired"


def test_github_link_requires_google_minimal_scope_and_account_isolation(tmp_path, monkeypatch):
    clear_cache()
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "g-cid")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "g-sec")
    monkeypatch.setenv("GITHUB_CLIENT_ID", "gh-cid")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "gh-sec")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    monkeypatch.setattr(store, "DB", tmp_path / "iso_v3.db")

    app_v3 = create_app(session_key_path=tmp_path / ".radar-session-key", secure=False)
    client_a = TestClient(app_v3)
    client_b = TestClient(app_v3)
    unauth = TestClient(app_v3)

    # Unauthenticated caller cannot start GitHub link or access protected overview/saved APIs
    assert unauth.get("/api/auth/github", follow_redirects=False).status_code == 401
    assert unauth.get("/api/github/overview").status_code == 401
    assert unauth.get("/api/saved").status_code == 401

    from urllib.parse import parse_qs, urlparse

    # Helper to sign in Google user on a TestClient
    def sign_in_google(cl, sub_id):
        loc = cl.get("/api/auth/google", follow_redirects=False).headers["location"]
        qs = parse_qs(urlparse(loc).query)

        class FakeGoogleClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def post(self, url, data=None, json=None, headers=None):
                return _make_mock_http_response(200, {"id_token": f"tok-{sub_id}"})

        monkeypatch.setattr(main.httpx, "AsyncClient", FakeGoogleClient)
        monkeypatch.setattr(
            main.google_id_token,
            "verify_oauth2_token",
            lambda t, r, a: {
                "iss": "https://accounts.google.com",
                "aud": "g-cid",
                "sub": sub_id,
                "nonce": qs["nonce"][0],
                "email": f"{sub_id}@example.com",
                "name": sub_id,
            },
        )
        cl.get("/api/auth/google/callback", params={"code": "c", "state": qs["state"][0]}, follow_redirects=False)

    sign_in_google(client_a, "sub-alpha")
    sign_in_google(client_b, "sub-beta")

    # Save item as User A — User B and Guest must NOT see it
    _with_csrf(client_a)
    assert (
        client_a.post(
            "/api/saved",
            json={
                "id": 4001,
                "repo": "django/django",
                "number": 4001,
                "title": "Alpha private workspace item",
                "url": "https://github.com/django/django/issues/4001",
            },
        ).status_code
        == 200
    )
    assert len(client_a.get("/api/saved").json()) == 1
    assert client_b.get("/api/saved").json() == []
    assert unauth.get("/api/saved").status_code == 401
    _with_csrf(unauth)
    assert unauth.patch("/api/saved/4001/stage", json={"stage": "ready"}).status_code == 401

    # Link GitHub on User A — assert ONLY scope=read:user (never public_repo or repo!)
    gh_loc = client_a.get("/api/auth/github", follow_redirects=False).headers["location"]
    gh_qs = parse_qs(urlparse(gh_loc).query)
    assert gh_qs["scope"] == ["read:user"]
    assert "public_repo" not in gh_loc

    class FakeGithubAuthClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None, json=None, headers=None):
            return _make_mock_http_response(200, {"access_token": "gho_alpha_secret"})

    async def fake_gh(path, tok=None, **kwargs):
        if path == "/user":
            assert tok == "gho_alpha_secret"
            return {
                "login": "alpha-dev",
                "avatar_url": "https://avatars.example.com/a.png",
                "name": "Alpha Dev",
                "html_url": "https://github.com/alpha-dev",
                "public_repos": 4,
                "followers": 10,
            }
        if path == "/users/alpha-dev/repos":
            assert tok == "gho_alpha_secret"
            return [
                {
                    "full_name": "alpha-dev/tool",
                    "name": "tool",
                    "html_url": "https://github.com/alpha-dev/tool",
                    "description": "CLI tool",
                    "language": "Python",
                    "stargazers_count": 5,
                    "open_issues_count": 1,
                    "updated_at": "2026-12-20T00:00:00Z",
                    "fork": False,
                    "private": False,
                    "visibility": "public",
                }
            ]
        if path == "/search/issues":
            q = kwargs.get("params", {}).get("q", "")
            if "is:pr" in q:
                return {"items": []}
            return {
                "items": [
                    {
                        "id": 700,
                        "repository_url": "https://api.github.com/repos/django/django",
                        "number": 700,
                        "title": "Python helper bug",
                        "html_url": "https://github.com/django/django/issues/700",
                        "labels": [{"name": "good first issue"}],
                        "assignees": [],
                        "comments": 0,
                        "updated_at": "2026-12-24T00:00:00Z",
                        "body": "Repro steps.",
                    }
                ]
            }
        raise AssertionError(f"Unexpected path: {path}")

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeGithubAuthClient)
    monkeypatch.setattr(main, "gh", fake_gh)

    with store.conn() as c:
        old_hashes = [r[0] for r in c.execute("select sid_hash from sessions where revoked_at is null").fetchall()]
    cb = client_a.get("/api/auth/callback", params={"code": "gh-c", "state": gh_qs["state"][0]}, follow_redirects=False)
    assert cb.status_code in (302, 307)
    # Session rotated on link; old session revoked and token encrypted in DB
    with store.conn() as c:
        placeholders = ",".join("?" * len(old_hashes))
        revoked_rows = c.execute(
            f"select sid_hash, revoked_at from sessions where sid_hash in ({placeholders})",
            old_hashes,
        ).fetchall()
        active_gh_rows = c.execute(
            "select sid_hash, github_token_enc from sessions where revoked_at is null and github_connected=1"
        ).fetchall()
    assert any(r[1] is not None for r in revoked_rows)
    assert len(active_gh_rows) == 1
    assert active_gh_rows[0][0] not in old_hashes
    assert active_gh_rows[0][1].startswith("v1:")
    assert "gho_alpha_secret" not in active_gh_rows[0][1]

    ov_a = client_a.get("/api/github/overview")
    assert ov_a.status_code == 200
    ov_data = ov_a.json()
    assert ov_data["github_connected"] is True
    assert ov_data["profile"]["login"] == "alpha-dev"
    assert ov_data["repos"][0]["full_name"] == "alpha-dev/tool"
    assert ov_data["opportunities"][0]["eligibility"]["status"] == "needs_review"
    assert "gho_alpha_secret" not in str(ov_data)

    # User B remains completely isolated (no GitHub link, cannot access User A's GitHub profile)
    ov_b = client_b.get("/api/github/overview").json()
    assert ov_b["github_connected"] is False
    assert ov_b["profile"] is None

    # Disconnect GitHub keeps Google session intact while clearing GitHub link
    _with_csrf(client_a)
    disc = client_a.post("/api/auth/github/disconnect")
    assert disc.status_code == 200 and disc.json()["github_connected"] is False
    me_after_disc = client_a.get("/api/me").json()
    assert me_after_disc["authenticated"] is True
    assert me_after_disc["github_connected"] is False


def test_triage_eligibility_waiting_label_comments_and_agents_md(monkeypatch):
    clear_cache()
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()

    # 1. Discovery with waiting-for-maintainer label -> penalized AND needs_review (never eligible)
    waiting_issue = {
        "id": 3423,
        "repository_url": "https://api.github.com/repos/apache/logging-log4j2",
        "number": 3423,
        "title": "Improve logger message",
        "html_url": "https://github.com/apache/logging-log4j2/issues/3423",
        "labels": [{"name": "good first issue"}, {"name": "waiting-for-maintainer"}],
        "assignees": [],
        "comments": 1,
        "created_at": now_iso,
        "updated_at": now_iso,
        "body": "Detailed report",
    }
    summary = summarize(waiting_issue, 2026)
    assert summary["score"] == 60  # 50 + 15 + 10 + 5 - 20 (NOT 80!)
    assert "waiting_maintainer" in summary["risk_flags"]
    assert summary["eligibility"]["status"] == "needs_review"

    # Even a clean discovery issue stays needs_review until deep analysis verifies duplicates & policies
    clean_issue = {
        "id": 3424,
        "repository_url": "https://api.github.com/repos/django/django",
        "number": 3424,
        "title": "Clean issue",
        "html_url": "https://github.com/django/django/issues/3424",
        "labels": [{"name": "good first issue"}],
        "assignees": [],
        "comments": 0,
        "created_at": now_iso,
        "updated_at": now_iso,
        "body": "Repro steps",
    }
    assert summarize(clean_issue, 2026)["eligibility"]["status"] == "needs_review"

    # 2. Deep analysis discovers AGENTS.md + README.md without CONTRIBUTING.md, plus claimed-in-comments signal
    import base64

    async def fake_gh(path, token=None, **kwargs):
        if path == "/repos/org/repo/issues/5":
            return {
                "id": 5,
                "number": 5,
                "title": "Fix config parser",
                "body": "See parser.py",
                "html_url": "https://github.com/org/repo/issues/5",
                "state": "open",
                "user": {"login": "reporter"},
                "created_at": now_iso,
                "updated_at": now_iso,
                "comments": 1,
                "labels": [{"name": "bug"}],
                "assignees": [],
            }
        if path == "/repos/org/repo":
            return {
                "private": False,
                "visibility": "public",
                "default_branch": "main",
                "stargazers_count": 50,
                "language": "Python",
                "license": {"spdx_id": "MIT"},
            }
        if path == "/repos/org/repo/issues/5/comments":
            return [
                {
                    "user": {"login": "eager-dev"},
                    "body": "I'm working on this right now, opening a PR soon!",
                    "html_url": "https://github.com/org/repo/issues/5#issuecomment-1",
                }
            ]
        if path == "/repos/org/repo/issues/5/timeline":
            return []
        if path == "/search/issues":
            return {"items": []}
        if path == "/repos/org/repo/git/trees/main":
            return {
                "truncated": False,
                "tree": [
                    {"type": "blob", "path": "AGENTS.md"},
                    {"type": "blob", "path": "README.md"},
                    {"type": "blob", "path": "src/parser.py"},
                ],
            }
        if path == "/repos/org/repo/contents/AGENTS.md":
            txt = "Do not submit AI-generated pull requests without disclosure."
            return {"html_url": "https://github.com/org/repo/blob/main/AGENTS.md", "content": base64.b64encode(txt.encode()).decode()}
        if path == "/repos/org/repo/contents/README.md":
            txt = "Welcome to Repo. See tests."
            return {"html_url": "https://github.com/org/repo/blob/main/README.md", "content": base64.b64encode(txt.encode()).decode()}
        raise AssertionError(f"Unexpected path (wasted request!): {path}")

    monkeypatch.setattr(github_api, "gh", fake_gh)
    ana = asyncio.run(github_api.analyze("org/repo", 5))
    assert ana["primary_contributing_found"] is False
    assert ana["ai_policy_warning"] is True
    assert ana["guidelines"]["sources"][0]["path"] == "AGENTS.md"
    assert len(ana["claimed_in_comments"]) == 1
    assert ana["eligibility"]["status"] == "needs_review"
    assert any(r["source"] == "comments" for r in ana["eligibility"]["reasons"])


def test_private_internal_unknown_repo_blocked_before_content_and_gemini(tmp_path, monkeypatch):
    """Fail closed on private/internal/unknown repos even when privileged tokens exist."""
    clear_cache()
    main.oauth_transactions.clear()
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_mock_privileged_server_token")
    monkeypatch.setenv("GEMINI_API_KEY", "mock-gemini-key")

    app_sec = create_app(session_key_path=tmp_path / ".radar-session-key", secure=False)
    unauth_client = TestClient(app_sec)
    user_without_gh = _make_authenticated_client(app_sec, email="nogh@example.com")

    # Unauthenticated caller is blocked with 401 on protected routes
    assert unauth_client.get("/api/analyze/acme/mock-private/12").status_code == 401
    assert unauth_client.get("/api/files/acme/mock-private").status_code == 401
    assert unauth_client.get("/api/reviews/acme/mock-private/12").status_code == 401

    # Also test an authenticated Google user who linked a privileged GitHub token
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "g-cid")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "g-sec")
    auth_client = TestClient(app_sec)
    from urllib.parse import parse_qs, urlparse

    g_loc = auth_client.get("/api/auth/google", follow_redirects=False).headers["location"]
    g_qs = parse_qs(urlparse(g_loc).query)

    class FakeGClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None, json=None, headers=None):
            return _make_mock_http_response(200, {"id_token": "tok"})

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeGClient)
    monkeypatch.setattr(
        main.google_id_token,
        "verify_oauth2_token",
        lambda t, r, a: {
            "iss": "https://accounts.google.com",
            "aud": "g-cid",
            "sub": "other-user",
            "email": "other@example.com",
            "nonce": g_qs["nonce"][0],
            "name": "Other User",
        },
    )
    auth_client.get(
        "/api/auth/google/callback",
        params={"code": "c", "state": g_qs["state"][0]},
        follow_redirects=False,
    )
    other_user = store.get_user_by_google_sub("other-user")
    enc_other = main._encrypt_secret(app_sec.state.token_cipher, "gho_mock_other_token")
    with store.conn() as c:
        c.execute(
            "update sessions set github_connected=1, github_data=?, github_token_enc=? where user_id=? and revoked_at is null",
            (json.dumps({"login": "other"}), enc_other, other_user["id"]),
        )
    _with_csrf(auth_client)

    def forbid_gemini(*args, **kwargs):
        raise AssertionError("Gemini must NEVER be invoked for private/internal/unknown repos")

    monkeypatch.setattr(agent.genai, "Client", forbid_gemini)

    scenarios = [
        {"private": True, "visibility": "private", "default_branch": "secret-main", "description": "TOP_SECRET_META"},
        {"private": False, "visibility": "internal", "default_branch": "corp-main", "description": "INTERNAL_META"},
        {"private": False, "default_branch": "mystery-main", "description": "UNKNOWN_VIS_META"},
        {"description": "MISSING_FLAGS_META"},
    ]

    for repo_meta in scenarios:
        calls = []

        async def guarded_gh(path, tok=None, **kwargs):
            calls.append((path, kwargs.get("nocache", False)))
            if path == "/repos/acme/mock-private":
                return dict(repo_meta)
            raise AssertionError(f"Content/secondary GitHub endpoint MUST NOT be reached: {path}")

        monkeypatch.setattr(github_api, "gh", guarded_gh)
        monkeypatch.setattr(main, "gh", guarded_gh)

        for cl in (user_without_gh, auth_client):
            calls.clear()
            r1 = cl.get("/api/analyze/acme/mock-private/12")
            r2 = cl.get("/api/files/acme/mock-private", params={"branch": "secret-main"})
            r3 = cl.get("/api/reviews/acme/mock-private/12")
            r4 = cl.post(
                "/api/plan",
                json={
                    "repo": "acme/mock-private",
                    "number": 12,
                    "paths": ["secrets.py"],
                    "policy_reviewed": True,
                },
            )
            for res in (r1, r2, r3, r4):
                assert res.status_code == 403
                body_txt = res.text
                assert "TOP_SECRET_META" not in body_txt
                assert "INTERNAL_META" not in body_txt
                assert "secret-main" not in body_txt
                assert "MISSING_FLAGS_META" not in body_txt

            # Every call hit ONLY fresh non-cached /repos/{repo} visibility check and nothing else
            assert calls == [("/repos/acme/mock-private", True)] * 4
            assert len(github_api._CACHE) == 0


def test_rejects_broad_github_oauth_scope_and_filters_private_overview_repos(tmp_path, monkeypatch):
    main.oauth_transactions.clear()
    clear_cache()
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "g-cid")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "g-sec")
    monkeypatch.setenv("GITHUB_CLIENT_ID", "gh-cid")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "gh-sec")

    app_scope = create_app(session_key_path=tmp_path / ".radar-session-key", secure=False)
    client = TestClient(app_scope)
    from urllib.parse import parse_qs, urlparse

    g_loc = client.get("/api/auth/google", follow_redirects=False).headers["location"]
    g_qs = parse_qs(urlparse(g_loc).query)

    class FakeHttp:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None, json=None, headers=None):
            if "googleapis.com" in url:
                return _make_mock_http_response(200, {"id_token": "tok"})
            return _make_mock_http_response(200, {"access_token": "gho_overbroad", "scope": "read:user,repo"})

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeHttp)
    monkeypatch.setattr(
        main.google_id_token,
        "verify_oauth2_token",
        lambda t, r, a: {
            "iss": "https://accounts.google.com",
            "aud": "g-cid",
            "sub": "sub-scope-check",
            "nonce": g_qs["nonce"][0],
            "name": "Scope Tester",
        },
    )
    client.get("/api/auth/google/callback", params={"code": "gc", "state": g_qs["state"][0]}, follow_redirects=False)

    # 1. Reject broad grant reported in token exchange response ("scope": "read:user,repo")
    gh_loc = client.get("/api/auth/github", follow_redirects=False).headers["location"]
    gh_state = parse_qs(urlparse(gh_loc).query)["state"][0]
    cb = client.get("/api/auth/callback", params={"code": "ghc", "state": gh_state}, follow_redirects=False)
    assert cb.status_code == 403
    assert client.get("/api/me").json()["github_connected"] is False

    # 2. Reject broad X-OAuth-Scopes header on /user inside github_api.gh
    class FakeHeaderClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def request(self, method, path, headers=None, **kwargs):
            class Resp:
                status_code = 200
                text = "{}"
                headers = {"X-OAuth-Scopes": "read:user, public_repo"}

                def json(self):
                    return {"login": "alice"}

            return Resp()

    monkeypatch.setattr(github_api.httpx, "AsyncClient", FakeHeaderClient)
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(github_api.gh("/user", token="gho_broad_header", nocache=True))
    assert exc_info.value.status_code == 403

    # 3. Link clean read:user grant, then confirm /api/github/overview filters out non-public repos
    class FakeGithubClean:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None, json=None, headers=None):
            return _make_mock_http_response(200, {"access_token": "gho_readonly", "scope": "read:user"})

    async def fake_overview_gh(path, tok=None, **kwargs):
        if path == "/user":
            return {"login": "clean-dev", "avatar_url": "", "name": "Clean", "html_url": "", "public_repos": 1}
        if path == "/users/clean-dev/repos":
            return [
                {"full_name": "clean-dev/pub", "name": "pub", "html_url": "https://github.com/clean-dev/pub", "private": False, "visibility": "public"},
                {"full_name": "clean-dev/priv", "name": "priv", "html_url": "https://github.com/clean-dev/priv", "private": True, "visibility": "private"},
                {"full_name": "clean-dev/intl", "name": "intl", "html_url": "https://github.com/clean-dev/intl", "private": False, "visibility": "internal"},
            ]
        if path == "/search/issues":
            return {"items": []}
        raise AssertionError(f"Unexpected path: {path}")

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeGithubClean)
    monkeypatch.setattr(main, "gh", fake_overview_gh)
    gh_loc2 = client.get("/api/auth/github", follow_redirects=False).headers["location"]
    gh_state2 = parse_qs(urlparse(gh_loc2).query)["state"][0]
    assert client.get("/api/auth/callback", params={"code": "ghc2", "state": gh_state2}, follow_redirects=False).status_code in (302, 307)
    ov = client.get("/api/github/overview")
    assert ov.status_code == 200
    assert [r["full_name"] for r in ov.json()["repos"]] == ["clean-dev/pub"]


def test_oauth_transactions_server_side_replay_expired_cross_session_and_disconnect_while_linking(
    tmp_path, monkeypatch
):
    import base64
    from urllib.parse import parse_qs, urlparse

    main.oauth_transactions.clear()
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "g-cid")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "g-sec")
    monkeypatch.setenv("GITHUB_CLIENT_ID", "gh-cid")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "gh-sec")

    app_tx = create_app(session_key_path=tmp_path / ".radar-session-key", secure=False)

    def decode_session_cookie(cookie_val: str) -> dict:
        payload_b64 = cookie_val.split(".")[0]
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        return json.loads(base64.urlsafe_b64decode(padded))

    # 1. Cookie stores ONLY opaque tx reference; never nonce, state, or PKCE code_verifier
    c_google = TestClient(app_tx)
    loc_g = c_google.get("/api/auth/google", follow_redirects=False).headers["location"]
    qs_g = parse_qs(urlparse(loc_g).query)
    pre_g_cookie = c_google.cookies.get("session")
    assert pre_g_cookie
    cookie_dict = decode_session_cookie(pre_g_cookie)
    assert "oauth_google_tx" in cookie_dict
    for sensitive in ("nonce", "code_verifier", "state", "access_token", "id_token"):
        assert sensitive not in cookie_dict
        assert sensitive not in pre_g_cookie

    google_token_calls = 0

    class FakeGoogleHttp:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None, json=None, headers=None):
            nonlocal google_token_calls
            google_token_calls += 1
            return _make_mock_http_response(200, {"id_token": "tok-1"})

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeGoogleHttp)
    monkeypatch.setattr(
        main.google_id_token,
        "verify_oauth2_token",
        lambda t, r, a: {
            "iss": "https://accounts.google.com",
            "aud": "g-cid",
            "sub": "sub-tx-user",
            "nonce": qs_g["nonce"][0],
            "name": "TX User",
        },
    )

    ok_g = c_google.get(
        "/api/auth/google/callback",
        params={"code": "g-code-1", "state": qs_g["state"][0]},
        follow_redirects=False,
    )
    assert ok_g.status_code in (302, 307)
    assert google_token_calls == 1

    # Replay with copied pre-callback cookie must fail WITHOUT contacting token endpoint
    replay_client = TestClient(app_tx)
    replay_client.cookies.set("session", pre_g_cookie)
    rep_g = replay_client.get(
        "/api/auth/google/callback",
        params={"code": "g-code-1", "state": qs_g["state"][0]},
        follow_redirects=False,
    )
    assert rep_g.status_code == 400
    assert google_token_calls == 1

    # 2. Expired Google OAuth state fails cleanly before exchange
    c_exp = TestClient(app_tx)
    loc_exp = c_exp.get("/api/auth/google", follow_redirects=False).headers["location"]
    st_exp = parse_qs(urlparse(loc_exp).query)["state"][0]
    for tx_v in main.oauth_transactions.values():
        tx_v["created_at"] = 1.0
    assert (
        c_exp.get(
            "/api/auth/google/callback",
            params={"code": "g-code-exp", "state": st_exp},
            follow_redirects=False,
        ).status_code
        == 400
    )
    assert google_token_calls == 1

    # Helper to sign in a fresh Google client
    def login_google(sub_id: str) -> TestClient:
        cl = TestClient(app_tx)
        l_url = cl.get("/api/auth/google", follow_redirects=False).headers["location"]
        l_qs = parse_qs(urlparse(l_url).query)
        monkeypatch.setattr(main.httpx, "AsyncClient", FakeGoogleHttp)
        monkeypatch.setattr(
            main.google_id_token,
            "verify_oauth2_token",
            lambda t, r, a: {
                "iss": "https://accounts.google.com",
                "aud": "g-cid",
                "sub": sub_id,
                "nonce": l_qs["nonce"][0],
                "name": sub_id,
            },
        )
        assert (
            cl.get(
                "/api/auth/google/callback",
                params={"code": f"code-{sub_id}", "state": l_qs["state"][0]},
                follow_redirects=False,
            ).status_code
            in (302, 307)
        )
        return cl

    c_alpha = login_google("sub-alpha-tx")
    c_beta = login_google("sub-beta-tx")

    # 3. GitHub tx cookie stores ONLY opaque reference; cross-session, expired state, and copied pre-callback replay fail
    gh_loc = c_alpha.get("/api/auth/github", follow_redirects=False).headers["location"]
    gh_state = parse_qs(urlparse(gh_loc).query)["state"][0]
    pre_gh_cookie = c_alpha.cookies.get("session")
    gh_cookie_dict = decode_session_cookie(pre_gh_cookie)
    assert "oauth_github_tx" in gh_cookie_dict
    assert "state" not in gh_cookie_dict

    # Cross-session: Beta tries to consume Alpha's state -> 400 (no tx in Beta's cookie)
    assert (
        c_beta.get(
            "/api/auth/callback",
            params={"code": "gh-c", "state": gh_state},
            follow_redirects=False,
        ).status_code
        == 400
    )

    # Expired GitHub OAuth state -> 400 before exchange
    c_gh_exp = login_google("sub-gh-exp")
    gh_exp_loc = c_gh_exp.get("/api/auth/github", follow_redirects=False).headers["location"]
    gh_exp_state = parse_qs(urlparse(gh_exp_loc).query)["state"][0]
    for k, v in main.oauth_transactions.items():
        if v.get("owner") == "google:sub-gh-exp":
            v["created_at"] = 1.0
    assert (
        c_gh_exp.get(
            "/api/auth/callback",
            params={"code": "gh-exp", "state": gh_exp_state},
            follow_redirects=False,
        ).status_code
        == 400
    )

    # Complete GitHub link cleanly on Alpha
    class FakeGithubOk:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None, json=None, headers=None):
            return _make_mock_http_response(200, {"access_token": "gho_ok", "scope": "read:user"})

    async def fake_gh_user(path, tok=None, **kwargs):
        assert path == "/user"
        return {"login": "alpha-gh", "avatar_url": "", "name": "Alpha", "html_url": "", "public_repos": 1}

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeGithubOk)
    monkeypatch.setattr(main, "gh", fake_gh_user)
    assert (
        c_alpha.get(
            "/api/auth/callback",
            params={"code": "gh-c", "state": gh_state},
            follow_redirects=False,
        ).status_code
        in (302, 307)
    )
    # Copied pre-callback GitHub cookie replay fails (both tx consumed AND old sid rotated out)
    c_replay_gh = TestClient(app_tx)
    c_replay_gh.cookies.set("session", pre_gh_cookie)
    rep_gh = c_replay_gh.get(
        "/api/auth/callback",
        params={"code": "gh-c", "state": gh_state},
        follow_redirects=False,
    )
    assert rep_gh.status_code in (400, 401)

    # 4. Logout while linking (during network await) MUST NOT resurrect old session
    c_logout_race = login_google("sub-logout-race")
    race_loc = c_logout_race.get("/api/auth/github", follow_redirects=False).headers["location"]
    race_state = parse_qs(urlparse(race_loc).query)["state"][0]
    race_cookie = c_logout_race.cookies.get("session")

    class FakeHttpLogoutDuringAwait:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None, json=None, headers=None):
            # Simulate concurrent POST /api/auth/logout while awaiting GitHub token exchange
            c_other = TestClient(app_tx)
            c_other.cookies.set("session", race_cookie)
            _with_csrf(c_other)
            assert c_other.post("/api/auth/logout").status_code == 200
            return _make_mock_http_response(200, {"access_token": "gho_should_not_resurrect", "scope": "read:user"})

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeHttpLogoutDuringAwait)
    race_res = c_logout_race.get(
        "/api/auth/callback",
        params={"code": "gh-race", "state": race_state},
        follow_redirects=False,
    )
    assert race_res.status_code == 401
    assert c_logout_race.get("/api/me").json()["authenticated"] is False
    race_user = store.get_user_by_google_sub("sub-logout-race")
    with store.conn() as c:
        active_cnt = c.execute(
            "select count(*) from sessions where user_id=? and revoked_at is null",
            (race_user["id"],),
        ).fetchone()[0]
    assert active_cnt == 0

    # 5. Disconnect while linking (during network await) MUST NOT overwrite disconnect or resurrect stale SID
    c_disc_race = login_google("sub-disc-race")
    disc_loc = c_disc_race.get("/api/auth/github", follow_redirects=False).headers["location"]
    disc_state = parse_qs(urlparse(disc_loc).query)["state"][0]
    disc_cookie = c_disc_race.cookies.get("session")
    c_disc_other = TestClient(app_tx)
    c_disc_other.cookies.set("session", disc_cookie)
    _with_csrf(c_disc_other)

    class FakeHttpDisconnectDuringAwait:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None, json=None, headers=None):
            # Simulate user clicking Disconnect GitHub (rotates sid & clears github) mid-exchange
            assert c_disc_other.post("/api/auth/github/disconnect").status_code == 200
            return _make_mock_http_response(200, {"access_token": "gho_stale_link", "scope": "read:user"})

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeHttpDisconnectDuringAwait)
    disc_cb = c_disc_race.get(
        "/api/auth/callback",
        params={"code": "gh-disc-race", "state": disc_state},
        follow_redirects=False,
    )
    assert disc_cb.status_code == 401
    # The active rotated session stays signed into Google WITHOUT the stale GitHub link
    me_disc = c_disc_other.get("/api/me").json()
    assert me_disc["authenticated"] is True
    assert me_disc["github_connected"] is False

    # 6. Bounded oauth_transactions store does not exceed OAUTH_TX_MAX_ENTRIES
    main.oauth_transactions.clear()
    for i in range(main.OAUTH_TX_MAX_ENTRIES + 25):
        TestClient(app_tx).get("/api/auth/google", follow_redirects=False)
    assert len(main.oauth_transactions) <= main.OAUTH_TX_MAX_ENTRIES


def test_unauthenticated_cannot_access_protected_routes():
    client = TestClient(app)
    csrf = _with_csrf(client)
    assert csrf

    protected_gets = [
        "/api/catalog",
        "/api/discover",
        "/api/analyze/django/django/1",
        "/api/files/django/django",
        "/api/saved",
        "/api/plans/django/django/1",
        "/api/contributions",
        "/api/contributions/public?username=octocat",
        "/api/github/overview",
        "/api/reviews/django/django/1",
    ]
    for url in protected_gets:
        assert client.get(url).status_code == 401, url

    assert client.post("/api/saved", json={"id": 1, "repo": "a/b", "number": 1, "title": "x", "url": "https://github.com/a/b/issues/1"}).status_code == 401
    assert client.delete("/api/saved/1").status_code == 401
    assert client.patch("/api/saved/1/stage", json={"stage": "ready"}).status_code == 401
    assert client.post("/api/plans/django/django/1", json={}).status_code == 401
    assert client.post("/api/plan", json={"repo": "django/django", "number": 1, "policy_reviewed": True}).status_code == 401
    assert client.post("/api/readiness", json={}).status_code == 401
    assert client.post("/api/compare-url", json={"repo": "django/django", "fork_owner": "a", "branch": "b", "readiness": {}, "explicit_approval": True}).status_code == 401
    assert client.post("/api/auth/github/disconnect").status_code == 401


def test_registration_validation_argon2_email_verification_and_missing_smtp(monkeypatch):
    client = TestClient(app)
    csrf = _with_csrf(client)

    # CSRF protection: missing token -> 403
    client_no_csrf = TestClient(app)
    assert client_no_csrf.post("/api/auth/login", json={"email": "csrf-test@example.com", "password": "x"}).status_code == 403

    # Disallowed Origin -> 403
    assert (
        client.post(
            "/api/auth/login",
            json={"email": "csrf-test@example.com", "password": "x"},
            headers={"X-CSRF-Token": csrf, "Origin": "https://evil.example"},
        ).status_code
        == 403
    )

    # Validation: bad email, mismatched password, weak password
    assert client.post("/api/auth/register", json={"full_name": "Pranav", "email": "not-an-email", "password": "StrongPass9!", "confirm_password": "StrongPass9!"}).status_code == 400
    assert client.post("/api/auth/register", json={"full_name": "Pranav", "email": "radar-auth-test-1@example.com", "password": "StrongPass9!", "confirm_password": "Different9!"}).status_code == 400
    assert client.post("/api/auth/register", json={"full_name": "Pranav", "email": "radar-auth-test-1@example.com", "password": "weak", "confirm_password": "weak"}).status_code == 400

    # Without email delivery configured: honest setup status, never auto-verified, never fake login, forgot-password returns 503
    for evar in ("EMAIL_PROVIDER", "RESEND_API_KEY", "RESEND_FROM", "SMTP_HOST", "SMTP_FROM"):
        monkeypatch.delenv(evar, raising=False)
    reg_no_smtp = client.post(
        "/api/auth/register",
        json={
            "full_name": "Alice Dev",
            "email": "Radar-auth-test-2@example.com",
            "password": "StrongPassword9!",
            "confirm_password": "StrongPassword9!",
        },
    )
    assert reg_no_smtp.status_code == 200
    reg_data = reg_no_smtp.json()
    assert reg_data["email_sent"] is False
    assert reg_data["email_delivery"] is False
    assert "token" not in reg_data

    # Password stored strictly as salted Argon2id hash (never plaintext)
    rec = store.get_user_by_email("radar-auth-test-2@example.com")
    assert rec is not None
    assert rec["password_hash"].startswith("$argon2id$")
    assert "StrongPassword9!" not in rec["password_hash"]
    assert rec["email_verified"] is False

    # Unverified account cannot log in (403)
    unver_login = client.post(
        "/api/auth/login",
        json={"email": "radar-auth-test-2@example.com", "password": "StrongPassword9!"},
    )
    assert unver_login.status_code == 403

    # Forgot password without SMTP returns honest 503 instead of simulating sent email
    assert client.post("/api/auth/forgot-password", json={"email": "radar-auth-test-2@example.com"}).status_code == 503

    # Duplicate email registration is rejected (409)
    assert (
        client.post(
            "/api/auth/register",
            json={
                "full_name": "Alice Clone",
                "email": "Radar-auth-test-2@example.com",
                "password": "AnotherPassword9!",
                "confirm_password": "AnotherPassword9!",
            },
        ).status_code
        == 409
    )

    # With SMTP configured (mocked delivery): resend -> capture verify_token -> verify -> login -> logout
    sent_emails = []
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_FROM", "noreply@example.com")
    monkeypatch.setattr(main, "send_auth_email", lambda to, subj, body: sent_emails.append((to, subj, body)) or True)

    res_resend = client.post("/api/auth/resend-verification", json={"email": "radar-auth-test-2@example.com"})
    assert res_resend.status_code == 200
    assert len(sent_emails) == 1
    from urllib.parse import parse_qs, urlparse

    link_line = next(line for line in sent_emails[0][2].splitlines() if "verify_token=" in line)
    verify_tok = parse_qs(urlparse(link_line).query)["verify_token"][0]

    # Invalid token fails, valid single-use token succeeds once, replay fails
    assert client.post("/api/auth/verify-email", json={"token": "invalid-tok"}).status_code == 400
    assert client.post("/api/auth/verify-email", json={"token": verify_tok}).status_code == 200
    assert client.post("/api/auth/verify-email", json={"token": verify_tok}).status_code == 400

    # Wrong password rejected (401)
    assert client.post("/api/auth/login", json={"email": "radar-auth-test-2@example.com", "password": "WrongPassword9!"}).status_code == 401

    # Valid verified login succeeds and unlocks protected endpoints
    ok_login = client.post("/api/auth/login", json={"email": "radar-auth-test-2@example.com", "password": "StrongPassword9!"})
    assert ok_login.status_code == 200
    assert client.get("/api/me").json()["authenticated"] is True
    assert client.get("/api/saved").status_code == 200

    # Logout locks protected routes again
    _with_csrf(client)
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/me").json()["authenticated"] is False
    assert client.get("/api/saved").status_code == 401


def test_password_reset_rate_limit_and_session_invalidation(monkeypatch):
    sent_emails = []
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_FROM", "noreply@example.com")
    monkeypatch.setattr(main, "send_auth_email", lambda to, subj, body: sent_emails.append((to, subj, body)) or True)

    cl = _make_authenticated_client(email="radar-auth-test-3@example.com", password="OldPassword9!")
    # Open second active session that MUST be revoked upon password reset
    cl2 = _make_authenticated_client(email="radar-auth-test-3@example.com", password="OldPassword9!")
    assert cl2.get("/api/me").json()["authenticated"] is True

    # Request reset
    fp = cl.post("/api/auth/forgot-password", json={"email": "radar-auth-test-3@example.com"})
    assert fp.status_code == 200
    assert len(sent_emails) == 1
    from urllib.parse import parse_qs, urlparse

    reset_line = next(line for line in sent_emails[0][2].splitlines() if "reset_token=" in line)
    reset_tok = parse_qs(urlparse(reset_line).query)["reset_token"][0]

    # Reset with new password invalidates token reuse and revokes active sessions
    _with_csrf(cl)
    rst = cl.post(
        "/api/auth/reset-password",
        json={"token": reset_tok, "password": "NewPassword9!", "confirm_password": "NewPassword9!"},
    )
    assert rst.status_code == 200
    # Replay same reset token -> 400
    assert (
        cl.post(
            "/api/auth/reset-password",
            json={"token": reset_tok, "password": "OtherPassword9!", "confirm_password": "OtherPassword9!"},
        ).status_code
        == 400
    )
    # Previously logged-in session cl2 was revoked
    assert cl2.get("/api/me").json()["authenticated"] is False
    assert cl2.get("/api/saved").status_code == 401

    # Old password fails, new password succeeds
    _with_csrf(cl)
    assert cl.post("/api/auth/login", json={"email": "radar-auth-test-3@example.com", "password": "OldPassword9!"}).status_code == 401
    assert cl.post("/api/auth/login", json={"email": "radar-auth-test-3@example.com", "password": "NewPassword9!"}).status_code == 200

    # Rate limiter blocks brute-force login attempts with 429 (limit=10 per email/window, 11th blocked)
    for _ in range(10):
        res = cl.post("/api/auth/login", json={"email": "radar-auth-test-4@example.com", "password": "WrongPassword9!"})
        assert res.status_code == 401
    throttled = cl.post("/api/auth/login", json={"email": "radar-auth-test-4@example.com", "password": "WrongPassword9!"})
    assert throttled.status_code == 429
    assert "Retry-After" in throttled.headers


def test_preserve_v3_google_data_no_auto_email_merge_and_explicit_link(monkeypatch):
    from urllib.parse import parse_qs, urlparse

    # 1. Seed pre-V4 Google saved issue & plan stored under `google:legacy-sub-777`
    v3_owner = "google:legacy-sub-777"
    store.save(
        v3_owner,
        {
            "id": 7701,
            "repo": "django/django",
            "number": 7701,
            "title": "Preserved V3 Google issue",
            "url": "https://github.com/django/django/issues/7701",
            "stage": "testing",
        },
    )
    store.save_plan(v3_owner, "django/django", 7701, {"mode": "manual", "stage": "testing", "plan_text": "Preserved plan"})

    monkeypatch.setenv("GOOGLE_CLIENT_ID", "g-cid")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "g-sec")

    class FakeGHttp:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None, json=None, headers=None):
            return _make_mock_http_response(200, {"id_token": "tok"})

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeGHttp)

    cl_v3 = TestClient(app)
    loc1 = cl_v3.get("/api/auth/google", follow_redirects=False).headers["location"]
    qs1 = parse_qs(urlparse(loc1).query)
    monkeypatch.setattr(
        main.google_id_token,
        "verify_oauth2_token",
        lambda t, r, a: {
            "iss": "https://accounts.google.com",
            "aud": "g-cid",
            "sub": "legacy-sub-777",
            "nonce": qs1["nonce"][0],
            "email": "radar-auth-test-5@example.com",
            "email_verified": True,
            "name": "V3 Owner",
        },
    )
    assert cl_v3.get("/api/auth/google/callback", params={"code": "c1", "state": qs1["state"][0]}, follow_redirects=False).status_code in (302, 307)
    saved_v3 = cl_v3.get("/api/saved").json()
    assert len(saved_v3) == 1 and saved_v3[0]["id"] == 7701
    assert cl_v3.get("/api/plans/django/django/7701").json()["plan"]["plan_text"] == "Preserved plan"

    # 2. Password account with email `radar-auth-test-6@example.com` saves item #801; Google login with same email does NOT auto-merge
    cl_pw = _make_authenticated_client(email="radar-auth-test-6@example.com", password="StrongPassword9!")
    assert (
        cl_pw.post(
            "/api/saved",
            json={
                "id": 801,
                "repo": "wagtail/wagtail",
                "number": 801,
                "title": "Password user private item",
                "url": "https://github.com/wagtail/wagtail/issues/801",
            },
        ).status_code
        == 200
    )

    cl_attacker_google = TestClient(app)
    loc2 = cl_attacker_google.get("/api/auth/google", follow_redirects=False).headers["location"]
    qs2 = parse_qs(urlparse(loc2).query)
    monkeypatch.setattr(
        main.google_id_token,
        "verify_oauth2_token",
        lambda t, r, a: {
            "iss": "https://accounts.google.com",
            "aud": "g-cid",
            "sub": "google-sep-999",
            "nonce": qs2["nonce"][0],
            "email": "radar-auth-test-6@example.com",
            "email_verified": True,
            "name": "Sep",
        },
    )
    auto_res = cl_attacker_google.get(
        "/api/auth/google/callback",
        params={"code": "c2", "state": qs2["state"][0]},
        follow_redirects=False,
    )
    assert auto_res.status_code in (302, 307)
    assert "auth_error=" in auto_res.headers["location"]
    assert cl_attacker_google.get("/api/me").json()["authenticated"] is False
    assert store.get_user_by_email("radar-auth-test-6@example.com")["google_sub"] is None

    # 3. Explicit verified link while signed into password account succeeds and keeps saved item #801
    loc3 = cl_pw.get("/api/auth/google?intent=link", follow_redirects=False).headers["location"]
    qs3 = parse_qs(urlparse(loc3).query)
    monkeypatch.setattr(
        main.google_id_token,
        "verify_oauth2_token",
        lambda t, r, a: {
            "iss": "https://accounts.google.com",
            "aud": "g-cid",
            "sub": "google-sep-999",
            "nonce": qs3["nonce"][0],
            "email": "radar-auth-test-6@example.com",
            "email_verified": True,
            "name": "Sep",
        },
    )
    link_res = cl_pw.get(
        "/api/auth/google/callback",
        params={"code": "c3", "state": qs3["state"][0]},
        follow_redirects=False,
    )
    assert link_res.status_code in (302, 307)
    assert "auth_error" not in link_res.headers["location"]
    assert cl_pw.get("/api/me").json()["google_linked"] is True
    assert len(cl_pw.get("/api/saved").json()) == 1


def test_persistent_session_survives_restart_with_encrypted_github_token_and_supabase_path(
    tmp_path, monkeypatch
):
    """Server sessions survive restarts via SQLite/Supabase with hashed SIDs and encrypted GitHub tokens."""
    from urllib.parse import parse_qs, urlparse

    clear_cache()
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "g-cid")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "g-sec")
    monkeypatch.setenv("GITHUB_CLIENT_ID", "gh-cid")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "gh-sec")
    monkeypatch.setattr(store, "DB", tmp_path / "v5_persist_radar.db")
    key_file = tmp_path / ".radar-session-key"

    app1 = create_app(session_key_path=key_file, secure=False)
    cl1 = TestClient(app1)

    g_loc = cl1.get("/api/auth/google", follow_redirects=False).headers["location"]
    g_qs = parse_qs(urlparse(g_loc).query)

    class FakeOAuthHttp:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, data=None, json=None, headers=None):
            if "googleapis.com" in url:
                return _make_mock_http_response(200, {"id_token": "mock.g.jwt"})
            return _make_mock_http_response(200, {"access_token": "gho_persist_secret_tok", "scope": "read:user"})

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeOAuthHttp)
    monkeypatch.setattr(
        main.google_id_token,
        "verify_oauth2_token",
        lambda t, r, a: {
            "iss": "https://accounts.google.com",
            "aud": "g-cid",
            "sub": "sub-persist-v5",
            "nonce": g_qs["nonce"][0],
            "email": "radar-auth-test-7@example.com",
            "email_verified": True,
            "name": "Persist User",
        },
    )
    assert cl1.get("/api/auth/google/callback", params={"code": "c1", "state": g_qs["state"][0]}, follow_redirects=False).status_code in (302, 307)

    gh_loc = cl1.get("/api/auth/github", follow_redirects=False).headers["location"]
    gh_qs = parse_qs(urlparse(gh_loc).query)

    async def fake_gh(path, tok=None, **kwargs):
        if path == "/user":
            return {"login": "persist-gh", "name": "Persist GH", "avatar_url": "https://a.example/1.png", "html_url": "https://github.com/persist-gh", "public_repos": 1, "followers": 2}
        if path in ("/user/repos", "/users/persist-gh/repos"):
            return [{"id": 1, "full_name": "persist-gh/app", "name": "app", "html_url": "https://github.com/persist-gh/app", "private": False, "visibility": "public", "language": "Python", "stargazers_count": 3, "open_issues_count": 1, "updated_at": "2026-12-24T00:00:00Z"}]
        if "/search/issues" in path:
            return {"items": []}
        raise AssertionError(f"Unexpected path: {path}")

    monkeypatch.setattr(main, "gh", fake_gh)
    assert cl1.get("/api/auth/callback", params={"code": "gh1", "state": gh_qs["state"][0]}, follow_redirects=False).status_code in (302, 307)
    _with_csrf(cl1)
    assert cl1.post("/api/saved", json={"id": 9901, "repo": "persist-gh/app", "number": 9901, "title": "Persisted item", "url": "https://github.com/persist-gh/app/issues/9901"}).status_code == 200

    persisted_cookie = cl1.cookies.get("session")
    assert persisted_cookie

    # Verify DB stores only SHA-256 hashed sid and encrypted token (never plaintext sid or GitHub token)
    with store.conn() as c:
        rows = c.execute("select sid_hash, github_token_enc, github_data from sessions where revoked_at is null").fetchall()
    assert len(rows) == 1
    assert len(rows[0][0]) == 64
    assert rows[0][1].startswith("v1:")
    assert "gho_persist_secret_tok" not in rows[0][1]
    assert "gho_persist_secret_tok" not in (rows[0][2] or "")

    # Simulate complete backend process restart using a fresh FastAPI instance and persisted DB + key
    app2 = create_app(session_key_path=key_file, secure=False)
    cl2 = TestClient(app2)
    cl2.cookies.set("session", persisted_cookie)
    me2 = cl2.get("/api/me").json()
    assert me2["authenticated"] is True
    assert me2["github_connected"] is True
    assert me2["github"]["login"] == "persist-gh"
    assert len(cl2.get("/api/saved").json()) == 1

    # Connected overview & PR search continue working immediately after restart using decrypted token
    captured_tokens = []

    async def fake_gh_after_restart(path, tok=None, **kwargs):
        captured_tokens.append(tok)
        return await fake_gh(path, tok=tok, **kwargs)

    monkeypatch.setattr(main, "gh", fake_gh_after_restart)
    ov2 = cl2.get("/api/github/overview")
    assert ov2.status_code == 200 and ov2.json()["github_connected"] is True
    assert "gho_persist_secret_tok" in captured_tokens

    contrib = cl2.get("/api/contributions")
    assert contrib.status_code == 200
    assert contrib.json()["connected"] is True
    assert contrib.json()["login"] == "persist-gh"
    assert "items" in contrib.json()

    # Different server secret fails closed on signature & cipher
    app3 = create_app(configured_secret="completely-different-secret-value-123456", secure=False)
    cl3 = TestClient(app3)
    cl3.cookies.set("session", persisted_cookie)
    assert cl3.get("/api/me").json()["authenticated"] is False
    fail_resp = cl3.get("/api/github/overview")
    assert fail_resp.status_code == 401
    assert fail_resp.headers.get("x-radar-auth-error") == "session_expired"

    # Supabase PostgREST persistence path (mocked _sup, no live network calls)
    monkeypatch.setenv("SUPABASE_URL", "https://mock.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "mock-service-role")
    sup_calls = []
    fake_rows = {}

    def fake_sup(table, method="GET", params=None, body=None, upsert=False):
        sup_calls.append((table, method, params, body))
        if table != "radar_sessions":
            return []
        if method == "POST":
            fake_rows[body["sid_hash"]] = dict(body)
            return [dict(body)]
        if method == "GET":
            key = (params or {}).get("sid_hash", "").replace("eq.", "")
            rec = fake_rows.get(key)
            return [dict(rec)] if rec else []
        if method == "PATCH":
            key = (params or {}).get("sid_hash", "").replace("eq.", "")
            rec = fake_rows.get(key)
            if rec and rec.get("revoked_at") is None:
                rec.update(body or {})
                return [dict(rec)]
            return []
        return []

    monkeypatch.setattr(store, "_sup", fake_sup)
    raw_sid, created_rec = store.create_server_session(
        "uid-sup", "google:sub-sup", "google", 3600, github_data={"login": "supdev"}, github_token_enc="v1:encrypted-blob"
    )
    assert created_rec["sid_hash"] == store.hash_session_id(raw_sid)
    assert raw_sid not in fake_rows
    fetched = store.get_server_session(raw_sid)
    assert fetched and fetched["github_token_enc"] == "v1:encrypted-blob"
    assert store.revoke_server_session(raw_sid) is True
    assert store.revoke_server_session(raw_sid) is False  # atomic: second revoke returns False
    assert store.get_server_session(raw_sid) is None
    assert any(c[0] == "radar_sessions" and c[1] == "POST" for c in sup_calls)


def test_resend_email_provider_https_and_generic_error_responses(tmp_path, monkeypatch):
    """Resend HTTPS API handles email delivery with prerequisite validation and constant non-enumerating errors."""
    monkeypatch.setattr(store, "DB", tmp_path / "resend_radar.db")
    monkeypatch.setenv("EMAIL_PROVIDER", "resend")
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.delenv("RESEND_FROM", raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.delenv("SMTP_FROM", raising=False)

    app_mail = create_app(session_key_path=tmp_path / ".radar-session-key", secure=False)
    cl = TestClient(app_mail)
    _with_csrf(cl)

    # Incomplete Resend prerequisites report email_delivery=False cleanly
    h_missing = cl.get("/api/health").json()
    assert h_missing["email_delivery"] is False
    assert h_missing["email_provider"] is None

    # Complete Resend prerequisites
    monkeypatch.setenv("RESEND_API_KEY", "re_mock_secret_123")
    monkeypatch.setenv("RESEND_FROM", "OpenSource Radar <onboarding@resend.dev>")
    h_ready = cl.get("/api/health").json()
    assert h_ready["email_delivery"] is True
    assert h_ready["email_provider"] == "resend"

    sent_requests = []
    should_fail = {"flag": False}

    class FakeResendHttp:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            sent_requests.append({"url": url, "headers": headers, "json": json})
            if should_fail["flag"]:
                return _make_mock_http_response(500, {"message": "Upstream Resend error"})
            return _make_mock_http_response(200, {"id": "email_123"})

    monkeypatch.setattr(main.httpx, "Client", FakeResendHttp)

    # 1. Successful registration via Resend HTTPS API sends token link
    reg_ok = cl.post(
        "/api/auth/register",
        json={
            "full_name": "Resend Alice",
            "email": "alice@example.com",
            "password": "StrongPassword9!",
            "confirm_password": "StrongPassword9!",
        },
    )
    assert reg_ok.status_code == 200
    assert reg_ok.json()["email_sent"] is True
    assert len(sent_requests) == 1
    assert sent_requests[0]["url"] == "https://api.resend.com/emails"
    assert sent_requests[0]["headers"]["Authorization"] == "Bearer re_mock_secret_123"
    assert sent_requests[0]["json"]["from"] == "OpenSource Radar <onboarding@resend.dev>"
    assert sent_requests[0]["json"]["to"] == ["alice@example.com"]

    from urllib.parse import parse_qs, unquote, urlparse

    body_text = sent_requests[0]["json"]["text"]
    verify_url = [line for line in body_text.splitlines() if "verify_token=" in line][0].strip()
    verify_tok = unquote(parse_qs(urlparse(verify_url).query)["verify_token"][0])

    assert cl.post("/api/auth/verify-email", json={"token": verify_tok}).status_code == 200
    assert cl.post("/api/auth/login", json={"email": "alice@example.com", "password": "StrongPassword9!"}).status_code == 200

    # 2. Failed Resend delivery returns honest email_sent=False on register and generic identical 200 on forgot/resend
    should_fail["flag"] = True
    reg_fail = cl.post(
        "/api/auth/register",
        json={
            "full_name": "Resend Bob",
            "email": "bob@example.com",
            "password": "StrongPassword9!",
            "confirm_password": "StrongPassword9!",
        },
    )
    assert reg_fail.status_code == 200
    assert reg_fail.json()["email_sent"] is False
    assert "re_mock_secret" not in reg_fail.text

    fp_known = cl.post("/api/auth/forgot-password", json={"email": "alice@example.com"})
    fp_unknown = cl.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    assert fp_known.status_code == 200 and fp_unknown.status_code == 200
    assert fp_known.json() == fp_unknown.json()

    rv_known = cl.post("/api/auth/resend-verification", json={"email": "bob@example.com"})
    rv_unknown = cl.post("/api/auth/resend-verification", json={"email": "nobody@example.com"})
    assert rv_known.status_code == 200 and rv_unknown.status_code == 200
    assert rv_known.json() == rv_unknown.json()

    # 3. Working Resend forgot-password + single-use reset revokes existing sessions
    should_fail["flag"] = False
    sent_requests.clear()
    fp_ok = cl.post("/api/auth/forgot-password", json={"email": "alice@example.com"})
    assert fp_ok.status_code == 200
    assert len(sent_requests) == 1
    reset_url = [line for line in sent_requests[0]["json"]["text"].splitlines() if "reset_token=" in line][0].strip()
    reset_tok = unquote(parse_qs(urlparse(reset_url).query)["reset_token"][0])

    assert (
        cl.post(
            "/api/auth/reset-password",
            json={
                "token": reset_tok,
                "password": "NewStrongPassword9!",
                "confirm_password": "NewStrongPassword9!",
            },
        ).status_code
        == 200
    )
    # Prior logged-in session was revoked by password reset
    expired_after_reset = cl.get("/api/saved")
    assert expired_after_reset.status_code == 401
    assert expired_after_reset.headers.get("x-radar-auth-error") == "session_expired"


def test_supabase_secret_key_and_service_role_header_modes(monkeypatch):
    """Support both legacy service_role JWTs and new opaque sb_secret_ keys safely in PostgREST headers."""
    monkeypatch.setenv("SUPABASE_URL", "https://mock.supabase.co")
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    assert store.remote() is False

    seen_headers = []

    class FakeHttpClient:
        def __init__(self, timeout=15, headers=None):
            seen_headers.append(dict(headers or {}))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def request(self, method, url, params=None, json=None):
            class Resp:
                content = b"[]"

                def raise_for_status(self):
                    return None

                def json(self):
                    return []

            return Resp()

    monkeypatch.setattr(store.httpx, "Client", FakeHttpClient)

    # 1. New Supabase secret key (`sb_secret_...`) -> sent via `apikey` only, NEVER as Authorization: Bearer
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_mock_opaque_key")
    assert store.remote() is True
    store._sup("radar_saved", "GET", params={"select": "id"})
    assert seen_headers[-1]["apikey"] == "sb_secret_mock_opaque_key"
    assert "Authorization" not in seen_headers[-1]

    # 2. Legacy `service_role` JWT (`eyJ...`) -> sent via both `apikey` and `Authorization: Bearer`
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "eyJ.mock.legacy.jwt")
    assert store.remote() is True
    store._sup("radar_saved", "GET", params={"select": "id"})
    assert seen_headers[-1]["apikey"] == "eyJ.mock.legacy.jwt"
    assert seen_headers[-1]["Authorization"] == "Bearer eyJ.mock.legacy.jwt"
