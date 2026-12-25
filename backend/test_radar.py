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
    client = TestClient(app)
    res = client.get("/api/catalog")
    assert res.status_code == 200
    data = res.json()
    assert len(data["types"]) == 8
    assert 2027 not in data["years"]
    assert 2027 in data["gsoc_unannounced_years"]
    for org in ORGS:
        assert 2027 not in org["years"]


def test_discover_gsoc_2027_returns_empty_and_disclaimer():
    client = TestClient(app)
    res = client.get("/api/discover", params={"mode": "gsoc", "year": 2027})
    assert res.status_code == 200
    data = res.json()
    assert data["items"] == []
    assert data["total"] == 0
    assert "2027" in data["note"]


def test_discover_validates_filters():
    client = TestClient(app)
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
    monkeypatch.setattr(store, "DB", tmp_path / "test_radar.db")

    client = TestClient(app)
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
    client = TestClient(app)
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
    client = TestClient(app)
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
    client = TestClient(app)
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
    client = TestClient(app)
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
    client = TestClient(app)

    res = client.get("/api/contributions/public", params={"username": "octocat"})
    assert res.status_code == 200
    data = res.json()
    assert data["mode"] == "public_lookup"
    assert data["authenticated"] is False
    assert data["username"] == "octocat"
    assert "is:pr is:public author:octocat" in captured["params"]["q"]
    assert data["counts"]["merged"] == 1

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

    client = TestClient(app)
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

    client = TestClient(app)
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
    monkeypatch.setattr(store, "DB", tmp_path / "restart_radar.db")

    key_file = tmp_path / ".radar-session-key"
    app1 = create_app(session_key_path=key_file, secure=False)
    assert key_file.exists()
    first_key = key_file.read_text(encoding="utf-8").strip()
    assert len(first_key) == 64

    client1 = TestClient(app1)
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

    # Simulate an active OAuth token in server memory before restart
    main.sessions["sid-live"] = {"token": "gho_secret_token", "login": "alice", "avatar": ""}
    saved_cookie = client1.cookies.get("session")
    assert saved_cookie

    # Simulated backend restart: empty in-memory sessions and new FastAPI/SessionMiddleware app
    main.sessions.clear()
    app2 = create_app(session_key_path=key_file, secure=False)
    assert key_file.read_text(encoding="utf-8").strip() == first_key

    client2 = TestClient(app2)
    client2.cookies.set("session", saved_cookie)
    saved_after = client2.get("/api/saved").json()
    assert len(saved_after) == 1
    assert saved_after[0]["id"] == 1001
    assert saved_after[0]["stage"] == "planned"
    assert client2.get("/api/plans/django/django/1001").json()["plan"]["plan_text"] == "Keep me"
    # OAuth tokens are strictly in-memory and never persisted across restart
    assert client2.get("/api/me").json()["connected"] is False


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
    monkeypatch.setattr(store, "DB", tmp_path / "iso_radar.db")

    test_app = create_app(session_key_path=tmp_path / ".radar-session-key", secure=False)
    guest_a = TestClient(test_app)
    guest_b = TestClient(test_app)

    issue = {
        "id": 2002,
        "repo": "wagtail/wagtail",
        "number": 2002,
        "title": "Guest A only",
        "url": "https://github.com/wagtail/wagtail/issues/2002",
    }
    assert guest_a.post("/api/saved", json=issue).status_code == 200
    assert (
        guest_a.post(
            "/api/plans/wagtail/wagtail/2002",
            json={"mode": "manual", "plan_text": "Private guest A plan"},
        ).status_code
        == 200
    )

    assert guest_b.get("/api/saved").json() == []
    assert guest_b.get("/api/plans/wagtail/wagtail/2002").json()["found"] is False
    assert guest_b.patch("/api/saved/2002/stage", json={"stage": "ready"}).status_code == 404
    assert guest_b.delete("/api/saved/2002").json()["deleted"] is False

    # Tampered cookie must not expose Guest A's data
    guest_tampered = TestClient(test_app)
    guest_tampered.cookies.set("session", "forged.invalid.signature")
    assert guest_tampered.get("/api/saved").json() == []
    assert len(guest_a.get("/api/saved").json()) == 1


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
    main.sessions.clear()
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "google-client-123")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "google-secret-xyz")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.setattr(store, "DB", tmp_path / "oidc_radar.db")

    app_oidc = create_app(session_key_path=tmp_path / ".radar-session-key", secure=False)
    client = TestClient(app_oidc)

    # Guest saves an item first — must NEVER be merged into Google account
    assert (
        client.post(
            "/api/saved",
            json={
                "id": 3001,
                "repo": "django/django",
                "number": 3001,
                "title": "Guest pre-login issue",
                "url": "https://github.com/django/django/issues/3001",
            },
        ).status_code
        == 200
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
    assert "token" not in str(me_data).lower()

    # Identity is keyed by google:<sub> and did NOT inherit or merge guest's saved item #3001
    assert client.get("/api/saved").json() == []

    # State replay must fail (tx popped on first use)
    replay = client.get(
        "/api/auth/google/callback",
        params={"code": "auth-code-1", "state": state},
        follow_redirects=False,
    )
    assert replay.status_code == 400

    # Logout destroys session cleanly
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/me").json()["authenticated"] is False


def test_google_oidc_rejects_bad_state_nonce_issuer_and_expired_session(tmp_path, monkeypatch):
    main.sessions.clear()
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

    # Expired server session -> authenticated False and blocks protected routes
    main.sessions["expired-sid"] = {
        "provider": "google",
        "sub": "sub-exp",
        "owner": "google:sub-exp",
        "expires_at": 100.0,
        "github": {"token": "gh_tok", "login": "alice"},
    }
    client_exp = TestClient(app_oidc)
    # Inject valid signed cookie pointing to expired-sid by logging in or checking _active_session via helper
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
    # Force session expiration
    for k in list(main.sessions):
        main.sessions[k]["expires_at"] = 1.0
    assert client_exp.get("/api/me").json()["authenticated"] is False
    assert client_exp.get("/api/github/overview").status_code == 401


def test_github_link_requires_google_minimal_scope_and_account_isolation(tmp_path, monkeypatch):
    main.sessions.clear()
    clear_cache()
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "g-cid")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "g-sec")
    monkeypatch.setenv("GITHUB_CLIENT_ID", "gh-cid")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "gh-sec")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    monkeypatch.setattr(store, "DB", tmp_path / "iso_v3.db")

    app_v3 = create_app(session_key_path=tmp_path / ".radar-session-key", secure=False)
    client_a = TestClient(app_v3)
    client_b = TestClient(app_v3)
    guest = TestClient(app_v3)

    # Guest cannot start GitHub link
    assert guest.get("/api/auth/github", follow_redirects=False).status_code == 401
    assert guest.get("/api/github/overview").status_code == 401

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
    assert guest.get("/api/saved").json() == []
    assert guest.patch("/api/saved/4001/stage", json={"stage": "ready"}).status_code == 404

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

    old_sid = [k for k, v in main.sessions.items() if v["sub"] == "sub-alpha"][0]
    cb = client_a.get("/api/auth/callback", params={"code": "gh-c", "state": gh_qs["state"][0]}, follow_redirects=False)
    assert cb.status_code in (302, 307)
    # Session rotated on link
    assert old_sid not in main.sessions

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
    main.sessions.clear()
    main.oauth_transactions.clear()
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_mock_privileged_server_token")
    monkeypatch.setenv("GEMINI_API_KEY", "mock-gemini-key")

    app_sec = create_app(session_key_path=tmp_path / ".radar-session-key", secure=False)
    guest_client = TestClient(app_sec)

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
            "nonce": g_qs["nonce"][0],
            "name": "Other User",
        },
    )
    auth_client.get(
        "/api/auth/google/callback",
        params={"code": "c", "state": g_qs["state"][0]},
        follow_redirects=False,
    )
    sid_list = list(main.sessions.keys())
    main.sessions[sid_list[0]]["github"] = {"token": "gho_mock_other_token", "login": "other"}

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

        for cl in (guest_client, auth_client):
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
    main.sessions.clear()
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

    main.sessions.clear()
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
    assert not any(v.get("sub") == "sub-logout-race" for v in main.sessions.values())

    # 5. Disconnect while linking (during network await) MUST NOT overwrite disconnect or resurrect stale SID
    c_disc_race = login_google("sub-disc-race")
    disc_loc = c_disc_race.get("/api/auth/github", follow_redirects=False).headers["location"]
    disc_state = parse_qs(urlparse(disc_loc).query)["state"][0]
    disc_cookie = c_disc_race.cookies.get("session")
    c_disc_other = TestClient(app_tx)
    c_disc_other.cookies.set("session", disc_cookie)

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
