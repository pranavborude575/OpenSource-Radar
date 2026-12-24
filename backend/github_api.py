import base64
import datetime
import hashlib
import os
import re
import time
from urllib.parse import quote

import httpx
from fastapi import HTTPException

from gsoc import ORGS, gsoc_info, membership

TYPES = {
    "Bug Fix": "bug",
    "New Feature": "enhancement",
    "Documentation": "documentation",
    "Testing": "test",
    "Performance": "performance",
    "Accessibility": "accessibility",
    "Refactoring": "refactor",
    "Security": "security",
}
LANGS = {
    "Python",
    "JavaScript",
    "TypeScript",
    "C++",
    "Go",
    "Rust",
    "Java",
    "Kotlin",
    "Ruby",
    "PHP",
    "C",
    "HTML",
    "CSS",
}
DIFFICULTY = {
    "Beginner": "good first issue",
    "Intermediate": "help wanted",
    "Advanced": None,
}

KNOWN_BOT_LOGINS = {
    "renovate",
    "renovate-bot",
    "forking-renovate",
    "dependabot",
    "dependabot-preview",
    "testlens-app",
    "github-actions",
    "greenkeeper",
    "snyk-bot",
    "allcontributors",
    "codecov-io",
    "sonarcloud",
    "stale",
}

AUTOMATED_DASHBOARD_TITLE_RE = re.compile(
    r"(?:"
    r"\bdependency\s+dashboard\b"
    r"|\b(?:test|testing|flaky\s+test|ci|build|release|coverage|nightly|security|vulnerability|audit|status|metrics|triage)\s+dashboard\b"
    r"|\brenovate\b.*\b(?:dashboard|dependencies|update)\b"
    r"|^(?:chore|build)\(deps(?:-dev)?\):"
    r"|^bump\s+\S+\s+from\s+\d"
    r")",
    re.I,
)

AUTOMATED_DASHBOARD_BODY_RE = re.compile(
    r"(?:"
    r"this issue lists renovate updates and detected dependencies"
    r"|docs\.renovatebot\.com/key-concepts/dashboard"
    r"|<!--\s*renovate-debug:"
    r")",
    re.I,
)

AUTOMATED_BOT_LABELS = {"renovate", "dependabot", "automated"}

_CACHE: dict[tuple, tuple[float, object]] = {}
_CACHE_TTL_SECONDS = 60.0
_CACHE_MAX_ENTRIES = 128


def clear_cache():
    _CACHE.clear()


def _cache_key(method: str, path: str, token: str | None, params: dict | None):
    raw_tok = token or os.getenv("GITHUB_TOKEN") or ""
    tok_tag = hashlib.sha256(raw_tok.encode("utf-8")).hexdigest()[:16] if raw_tok else "anon"
    param_items = tuple(sorted((str(k), str(v)) for k, v in (params or {}).items()))
    return (method, path, tok_tag, param_items)


async def gh(path, token=None, method="GET", client=None, nocache=False, **kwargs):
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    resolved_token = token or os.getenv("GITHUB_TOKEN")
    if resolved_token:
        headers["Authorization"] = "Bearer " + resolved_token

    params = kwargs.get("params")
    key = _cache_key(method, path, token, params) if method == "GET" and not nocache else None
    if key and not os.getenv("RADAR_DISABLE_CACHE"):
        entry = _CACHE.get(key)
        if entry and (time.monotonic() - entry[0]) < _CACHE_TTL_SECONDS:
            return entry[1]

    async def _send(c: httpx.AsyncClient):
        try:
            response = await c.request(method, path, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise HTTPException(
                502,
                "Unable to reach GitHub API right now. Check network connectivity and retry.",
            ) from exc
        if response.status_code >= 400:
            is_rate = response.status_code == 429 or (
                response.status_code == 403
                and (
                    response.headers.get("X-RateLimit-Remaining") == "0"
                    or "rate limit" in response.text.lower()
                )
            )
            status = 429 if response.status_code in (403, 429) else response.status_code
            detail = (
                "GitHub API rate limit reached. Connect GitHub OAuth or configure GITHUB_TOKEN in backend/.env for higher limits."
                if is_rate
                else f"GitHub request failed: {response.status_code}. Check rate limits, visibility or permissions."
            )
            raise HTTPException(status, detail)
        data = response.json()
        if key and not os.getenv("RADAR_DISABLE_CACHE"):
            if len(_CACHE) >= _CACHE_MAX_ENTRIES:
                _CACHE.clear()
            _CACHE[key] = (time.monotonic(), data)
        return data

    if client is not None:
        return await _send(client)
    async with httpx.AsyncClient(base_url="https://api.github.com", timeout=25) as own_client:
        return await _send(own_client)


def safe_repo(repo):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or ".." in repo:
        raise HTTPException(400, "Invalid repository")
    return repo


def safe_owner(owner):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,39}", owner) or ".." in owner:
        raise HTTPException(400, "Invalid GitHub owner")
    return owner


def safe_branch(branch):
    if (
        not branch
        or len(branch) > 120
        or not re.fullmatch(r"[A-Za-z0-9._/-]+", branch)
        or ".." in branch
        or "//" in branch
        or branch.startswith("/")
        or branch.endswith("/")
    ):
        raise HTTPException(400, "Invalid branch name")
    return branch


def labels(issue):
    return [l["name"] for l in issue.get("labels", [])]


def is_automated_dashboard(issue):
    user = issue.get("user") or {}
    login = (user.get("login") or "").lower()
    user_type = (user.get("type") or "").lower()
    if user_type == "bot" or login.endswith("[bot]") or login in KNOWN_BOT_LOGINS:
        return True

    title = issue.get("title") or ""
    if AUTOMATED_DASHBOARD_TITLE_RE.search(title):
        return True

    body = issue.get("body") or ""
    if AUTOMATED_DASHBOARD_BODY_RE.search(body):
        return True

    label_names = {s.lower() for s in labels(issue)}
    if label_names & AUTOMATED_BOT_LABELS:
        return True

    return False


def score(issue):
    names = {s.lower() for s in labels(issue)}
    points = (
        50
        + 15 * ("good first issue" in names)
        + 12 * ("help wanted" in names)
        + 10 * bool(issue.get("body"))
        - 35 * bool(issue.get("assignees"))
        - 10 * ("wontfix" in names)
        - 70 * is_automated_dashboard(issue)
    )
    return max(0, min(100, points))


def summarize(issue, year):
    repo = issue["repository_url"].split("/repos/")[-1]
    return {
        "id": issue["id"],
        "repo": repo,
        "number": issue["number"],
        "title": issue["title"],
        "url": issue["html_url"],
        "labels": labels(issue),
        "score": score(issue),
        "assigned": bool(issue.get("assignees")),
        "comments": issue.get("comments", 0),
        "updated": issue["updated_at"],
        "summary": (issue.get("body") or "")[:300],
        "gsoc": membership(repo.split("/")[0], year, repo=repo),
    }


async def discover(kind, language, difficulty, mode, year, query, token=None):
    # Search qualifiers are generated from allowlisted choices, and query text is restricted.
    if kind not in TYPES and kind != "All":
        raise HTTPException(400, "Unknown contribution type")
    if language not in LANGS and language != "All":
        raise HTTPException(400, "Unsupported language")
    if difficulty not in DIFFICULTY and difficulty != "All":
        raise HTTPException(400, "Unknown difficulty")
    if mode not in ("general", "gsoc"):
        raise HTTPException(400, "Unknown discovery mode")

    parts = ["is:issue", "is:open", "no:assignee", "is:public", "archived:false"]
    if kind != "All":
        parts.append(f'label:"{TYPES[kind]}"')
    if language != "All":
        parts.append(f'language:"{language}"')
    if DIFFICULTY.get(difficulty):
        parts.append(f'label:"{DIFFICULTY[difficulty]}"')
    clean_query = re.sub(r"[^a-zA-Z0-9 _.-]", " ", query or "").strip()[:80]
    if clean_query:
        parts.append(clean_query)

    if mode == "gsoc":
        owners = [o["owner"] for o in ORGS if year in o["years"]]
        if not owners:
            return {
                "items": [],
                "total": 0,
                "filtered_automated": 0,
                "note": f"No verified organizations in the curated dataset for {year}. 2027 is not assumed.",
                "query": "",
            }
        # GitHub search accepts multiple org qualifiers.
        parts.extend(f"org:{owner}" for owner in owners)

    r = await gh(
        "/search/issues",
        token,
        params={"q": " ".join(parts), "sort": "updated", "order": "desc", "per_page": 50},
    )

    raw_items = r.get("items", [])
    human_issues = []
    filtered_automated = 0
    for issue in raw_items:
        if is_automated_dashboard(issue):
            filtered_automated += 1
            continue
        human_issues.append(issue)

    items = [summarize(i, year) for i in human_issues]
    if mode == "gsoc":
        items = [i for i in items if i["gsoc"]]
        items.sort(
            key=lambda x: (x["score"], bool((x.get("gsoc") or {}).get("is_listed_project"))),
            reverse=True,
        )
    else:
        items.sort(key=lambda x: x["score"], reverse=True)

    return {
        "items": items[:30],
        "total": r.get("total_count", len(items)),
        "filtered_automated": filtered_automated,
        "note": (
            "Scores are heuristic and automated maintenance dashboards are excluded; "
            "open PRs, guidelines, and GSoC project eligibility must be reviewed before work."
        ),
        "query": " ".join(parts),
    }


async def analyze(repo, number, token=None):
    repo = safe_repo(repo)
    if number < 1:
        raise HTTPException(400, "Invalid issue number")

    async with httpx.AsyncClient(base_url="https://api.github.com", timeout=25) as client:
        i = await gh(f"/repos/{repo}/issues/{number}", token, client=client)
        if "pull_request" in i:
            raise HTTPException(400, "Expected an issue, not a pull request")
        repository = await gh(f"/repos/{repo}", token, client=client)
        comments = await gh(
            f"/repos/{repo}/issues/{number}/comments",
            token,
            client=client,
            params={"per_page": 30},
        )

        linked = []
        seen_urls = set()

        try:
            timeline = await gh(
                f"/repos/{repo}/issues/{number}/timeline",
                token,
                client=client,
                params={"per_page": 100},
            )
            for event in timeline if isinstance(timeline, list) else []:
                src = (event.get("source") or {}).get("issue") or {}
                if src.get("pull_request") and src.get("state") == "open":
                    url = src.get("html_url")
                    if url and url not in seen_urls:
                        seen_urls.add(url)
                        linked.append(
                            {
                                "number": src.get("number"),
                                "title": src.get("title"),
                                "url": url,
                                "source": "timeline",
                            }
                        )
        except HTTPException as exc:
            if exc.status_code not in (404, 410):
                raise

        search_limited = False
        try:
            prs = await gh(
                "/search/issues",
                token,
                client=client,
                params={"q": f'repo:{repo} is:pr is:open "#{number}" in:title,body', "per_page": 20},
            )
            for p in prs.get("items", []):
                url = p.get("html_url")
                if url and url not in seen_urls:
                    seen_urls.add(url)
                    linked.append(
                        {
                            "number": p.get("number"),
                            "title": p.get("title"),
                            "url": url,
                            "source": "search",
                        }
                    )
        except HTTPException as exc:
            if exc.status_code != 429:
                raise
            search_limited = True
            recent_prs = await gh(
                f"/repos/{repo}/pulls",
                token,
                client=client,
                params={"state": "open", "per_page": 50},
            )
            ref_pattern = re.compile(rf"(?:#|GH-){number}\b", re.I)
            for p in recent_prs if isinstance(recent_prs, list) else []:
                haystack = f"{p.get('title') or ''}\n{p.get('body') or ''}"
                if ref_pattern.search(haystack):
                    url = p.get("html_url")
                    if url and url not in seen_urls:
                        seen_urls.add(url)
                        linked.append(
                            {
                                "number": p.get("number"),
                                "title": p.get("title"),
                                "url": url,
                                "source": "recent_prs",
                            }
                        )

        guide = None
        for path in ["CONTRIBUTING.md", ".github/CONTRIBUTING.md", "docs/CONTRIBUTING.md", "CONTRIBUTING.rst"]:
            try:
                f = await gh(f"/repos/{repo}/contents/{path}", token, client=client)
                if isinstance(f, dict) and f.get("content"):
                    guide = {
                        "path": path,
                        "url": f["html_url"],
                        "text": base64.b64decode(f["content"]).decode("utf-8", errors="replace")[:12000],
                    }
                    break
            except HTTPException as e:
                if e.status_code != 404:
                    raise

    ai_policy_warning = bool(
        guide
        and re.search(
            r"AI[- ]generated|artificial intelligence|AI tools?|no AI|LLM|Copilot|ChatGPT",
            guide["text"],
            re.I,
        )
    )

    automated = is_automated_dashboard(i)
    gsoc_match = gsoc_info(repo.split("/")[0], repo=repo)

    warnings = []
    if i["state"] != "open":
        warnings.append("Issue is no longer open.")
    if automated:
        warnings.append("Automated or maintenance dashboard issue detected; verify whether human contributions are accepted.")
    if i.get("assignees"):
        warnings.append("Assigned: contact maintainers before working.")
    if linked:
        warnings.append("Potential duplicate: review linked or matching open pull requests.")
    if search_limited:
        warnings.append(
            "GitHub Search API rate limit reached during duplicate PR scan; checked timeline references and latest 50 open PRs instead."
        )
    if not guide:
        warnings.append("Contribution guideline file not found; check README and repository policies manually.")
    if ai_policy_warning:
        warnings.append("Guidelines mention AI; review the exact policy before assisted work.")
    if not repository.get("license"):
        warnings.append("Repository license not detected; verify contribution permissions.")
    if gsoc_match and not gsoc_match.get("is_listed_project"):
        warnings.append(
            "Repository belongs to a GSoC-participating GitHub organization namespace, not a verified individual GSoC project listing."
        )

    license_obj = repository.get("license") or {}
    return {
        "id": i["id"],
        "repo": repo,
        "number": number,
        "title": i["title"],
        "body": i.get("body") or "",
        "url": i["html_url"],
        "state": i["state"],
        "author": (i.get("user") or {}).get("login") or "ghost",
        "updated": i.get("updated_at"),
        "comments_count": i.get("comments", 0),
        "default_branch": repository["default_branch"],
        "stars": repository.get("stargazers_count", 0),
        "language": repository.get("language"),
        "license": license_obj.get("spdx_id") or license_obj.get("name"),
        "gsoc": gsoc_match,
        "labels": labels(i),
        "assigned": bool(i.get("assignees")),
        "automated_dashboard": automated,
        "duplicate_prs": linked,
        "comments": [
            {
                "author": (c.get("user") or {}).get("login") or "ghost",
                "body": (c.get("body") or "")[:1500],
                "url": c["html_url"],
            }
            for c in (comments if isinstance(comments, list) else [])
        ],
        "guidelines": guide,
        "ai_policy_warning": ai_policy_warning,
        "warnings": warnings,
        "score": max(0, score(i) - 25 * bool(linked)),
        "verified_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }


async def repo_files(repo, branch=None, query="", token=None):
    repo = safe_repo(repo)
    async with httpx.AsyncClient(base_url="https://api.github.com", timeout=25) as client:
        if not branch:
            repository = await gh(f"/repos/{repo}", token, client=client)
            branch = repository["default_branch"]
        branch = safe_branch(branch)
        tree = await gh(
            f"/repos/{repo}/git/trees/{quote(branch, safe='')}",
            token,
            client=client,
            params={"recursive": "1"},
        )
    q_lower = (query or "").strip().lower()
    files = [
        item["path"]
        for item in tree.get("tree", [])
        if item.get("type") == "blob"
        and item.get("path")
        and (not q_lower or q_lower in item["path"].lower())
    ]
    return {
        "repo": repo,
        "branch": branch,
        "truncated": bool(tree.get("truncated")),
        "files": files[:200],
        "total_matched": len(files),
    }
