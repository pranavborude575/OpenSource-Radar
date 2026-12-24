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
        if "/contents/" in path and "CONTRIBUTING" in path:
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
    assert any("guideline" in w.lower() for w in data["warnings"])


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
    monkeypatch.delenv("GITHUB_CLIENT_ID", raising=False)
    monkeypatch.delenv("GITHUB_CLIENT_SECRET", raising=False)
    assert client.get("/api/auth/github").status_code == 503

    res = client.get("/api/auth/callback", params={"error": "access_denied"}, follow_redirects=False)
    assert res.status_code in (302, 307)
    assert "auth_error=access_denied" in res.headers["location"]


def test_files_endpoint_filters_blobs(monkeypatch):
    clear_cache()

    async def fake_gh(path, token=None, **kwargs):
        if path == "/repos/django/django":
            return {"default_branch": "main"}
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
