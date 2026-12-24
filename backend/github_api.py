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
SORT_OPTIONS = ("score", "updated", "newest", "comments_asc")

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

_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "have", "has", "not",
    "are", "was", "were", "will", "can", "into", "when", "where", "what", "which",
    "while", "after", "before", "issue", "bug", "error", "failed", "fail", "failing",
    "support", "add", "fix", "update", "use", "using", "make", "work", "works",
    "should", "would", "could", "does", "doesn", "need", "needs", "allow", "return",
    "value", "type", "none", "true", "false", "code", "file", "files", "test",
    "tests", "repo", "github", "line", "lines", "expected", "actual", "steps",
}

_SKIP_TREE_PREFIXES = (
    ".git/", "node_modules/", ".venv/", "venv/", "dist/", "build/", "__pycache__/", ".pytest_cache/",
)
_SKIP_TREE_EXTS = (
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico", ".woff", ".woff2",
    ".ttf", ".eot", ".pdf", ".zip", ".tar", ".gz", ".lock", ".min.js", ".min.css", ".map",
)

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


def safe_file_path(path: str):
    if (
        not path
        or len(path) > 200
        or "\\" in path
        or any(ord(ch) < 32 for ch in path)
        or any(part in (".", "..", "") for part in path.split("/"))
    ):
        raise HTTPException(400, "Invalid file path")
    return path


def labels(issue):
    return [l["name"] for l in issue.get("labels", [])]


def _days_since(iso_str: str | None) -> int | None:
    if not iso_str or not isinstance(iso_str, str):
        return None
    try:
        dt = datetime.datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        delta = datetime.datetime.now(datetime.timezone.utc) - dt
        return max(0, delta.days)
    except ValueError:
        return None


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


def score_breakdown(
    issue,
    duplicate_prs: list | None = None,
    has_guidelines: bool | None = None,
    has_license: bool | None = None,
):
    names = {s.lower() for s in labels(issue)}
    reasons = [{"label": "Base open issue", "delta": 50, "kind": "neutral", "evidence": "Open issue baseline"}]
    risk_flags = []
    points = 50

    if "good first issue" in names:
        points += 15
        reasons.append(
            {
                "label": "good first issue",
                "delta": 15,
                "kind": "positive",
                "evidence": "Maintainer label 'good first issue' present",
            }
        )
    if "help wanted" in names:
        points += 12
        reasons.append(
            {
                "label": "help wanted",
                "delta": 12,
                "kind": "positive",
                "evidence": "Maintainer label 'help wanted' present",
            }
        )

    body = (issue.get("body") or "").strip()
    if body:
        points += 10
        reasons.append(
            {
                "label": "Problem description",
                "delta": 10,
                "kind": "positive",
                "evidence": f"Issue body provided ({len(body)} chars)",
            }
        )
    else:
        risk_flags.append("empty_body")
        reasons.append(
            {
                "label": "Missing description",
                "delta": 0,
                "kind": "risk",
                "evidence": "Issue body is empty; verify reproduction scope manually",
            }
        )

    assignees = issue.get("assignees") or []
    if assignees:
        points -= 35
        risk_flags.append("assigned")
        reasons.append(
            {
                "label": "Assigned",
                "delta": -35,
                "kind": "risk",
                "evidence": f"{len(assignees)} assignee(s) already assigned",
            }
        )
    else:
        reasons.append(
            {
                "label": "Unassigned",
                "delta": 0,
                "kind": "positive",
                "evidence": "No GitHub assignee listed",
            }
        )

    if "wontfix" in names:
        points -= 10
        risk_flags.append("discouraging_label")
        reasons.append(
            {
                "label": "wontfix label",
                "delta": -10,
                "kind": "risk",
                "evidence": "Label 'wontfix' present",
            }
        )
    if names & {"invalid", "duplicate"}:
        points -= 15
        risk_flags.append("discouraging_label")
        reasons.append(
            {
                "label": "Discouraging label",
                "delta": -15,
                "kind": "risk",
                "evidence": "Label 'invalid' or 'duplicate' present",
            }
        )

    stale_days = _days_since(issue.get("updated_at"))
    age_days = _days_since(issue.get("created_at"))
    if stale_days is not None:
        if stale_days <= 30:
            points += 5
            reasons.append(
                {
                    "label": "Recently active",
                    "delta": 5,
                    "kind": "positive",
                    "evidence": f"Updated {stale_days}d ago",
                }
            )
        elif stale_days > 365:
            points -= 15
            risk_flags.append("stale")
            reasons.append(
                {
                    "label": "Stale thread (>1y)",
                    "delta": -15,
                    "kind": "risk",
                    "evidence": f"Last updated {stale_days}d ago; confirm issue is still wanted",
                }
            )
        elif stale_days > 180:
            points -= 8
            risk_flags.append("stale")
            reasons.append(
                {
                    "label": "Aging thread (>180d)",
                    "delta": -8,
                    "kind": "risk",
                    "evidence": f"Last updated {stale_days}d ago",
                }
            )

    comments_count = issue.get("comments", 0) or 0
    if comments_count >= 15:
        points -= 5
        risk_flags.append("high_discussion")
        reasons.append(
            {
                "label": "High discussion",
                "delta": -5,
                "kind": "risk",
                "evidence": f"{comments_count} comments — check for unresolved design debates",
            }
        )

    if is_automated_dashboard(issue):
        points -= 70
        risk_flags.append("automated")
        reasons.append(
            {
                "label": "Automated dashboard",
                "delta": -70,
                "kind": "risk",
                "evidence": "Bot or maintenance dashboard detected",
            }
        )

    if duplicate_prs:
        points -= 25
        risk_flags.append("duplicate_pr")
        reasons.append(
            {
                "label": "Open duplicate PR(s)",
                "delta": -25,
                "kind": "risk",
                "evidence": f"{len(duplicate_prs)} open PR(s) reference this issue",
            }
        )
    if has_guidelines is False:
        risk_flags.append("no_guidelines")
    if has_license is False:
        risk_flags.append("no_license")

    final_score = max(0, min(100, points))
    return {
        "score": final_score,
        "reasons": reasons,
        "risk_flags": risk_flags,
        "is_stale": "stale" in risk_flags,
        "is_risky": bool(set(risk_flags) - {"no_guidelines", "no_license"}),
        "activity": {
            "created_at": issue.get("created_at"),
            "updated_at": issue.get("updated_at"),
            "age_days": age_days,
            "stale_days": stale_days,
            "comments": comments_count,
        },
    }


def score(issue):
    return score_breakdown(issue)["score"]


def summarize(issue, year):
    repo = issue["repository_url"].split("/repos/")[-1]
    gsoc = membership(repo.split("/")[0], year, repo=repo)
    breakdown = score_breakdown(issue)
    return {
        "id": issue["id"],
        "repo": repo,
        "number": issue["number"],
        "title": issue["title"],
        "url": issue["html_url"],
        "labels": labels(issue),
        "score": breakdown["score"],
        "score_reasons": breakdown["reasons"],
        "risk_flags": breakdown["risk_flags"],
        "is_stale": breakdown["is_stale"],
        "is_risky": breakdown["is_risky"],
        "activity": breakdown["activity"],
        "checks": {
            "assignment": "risk_assigned" if issue.get("assignees") else "verified_clear",
            "duplicate_prs": "not_checked",
            "guidelines": "not_checked",
            "license": "not_checked",
            "gsoc": (
                "verified_listed_repo"
                if (gsoc and gsoc.get("is_listed_project"))
                else ("org_only_unverified_project" if gsoc else "none")
            ),
            "maintainer_approval": "unverified",
        },
        "assigned": bool(issue.get("assignees")),
        "comments": issue.get("comments", 0),
        "created": issue.get("created_at"),
        "updated": issue["updated_at"],
        "summary": (issue.get("body") or "")[:300],
        "gsoc": gsoc,
    }


def _extract_issue_signals(title: str, body: str):
    text = f"{title or ''}\n{body or ''}"
    explicit_paths = {
        m.lower()
        for m in re.findall(r"(?<![A-Za-z0-9_.-])([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+)", text)
    }
    explicit_filenames = {
        m.lower()
        for m in re.findall(
            r"\b([A-Za-z0-9_-]+\.(?:py|js|jsx|ts|tsx|go|rs|java|kt|rb|php|c|cpp|h|hpp|md|rst|css|html|yml|yaml|json|toml))\b",
            text,
        )
    }
    backticks = re.findall(r"`([^`\n]{2,80})`", text)

    tokens = set()
    for chunk in [text, *backticks]:
        for raw_tok in re.findall(r"[A-Za-z][A-Za-z0-9_]{2,40}", chunk):
            # Split camelCase and snake_case into meaningful lower tokens
            parts = re.sub(r"([a-z])([A-Z])", r"\1 \2", raw_tok).replace("_", " ").split()
            for part in parts + [raw_tok]:
                low = part.lower()
                if len(low) >= 3 and low not in _STOPWORDS:
                    tokens.add(low)
    return explicit_paths, explicit_filenames, tokens


def _classify_tree_path(path: str) -> str:
    low = path.lower()
    base = low.rsplit("/", 1)[-1]
    if (
        "/test/" in f"/{low}"
        or "/tests/" in f"/{low}"
        or "/__tests__/" in f"/{low}"
        or "/spec/" in f"/{low}"
        or base.startswith("test_")
        or "_test." in base
        or ".test." in base
        or ".spec." in base
    ):
        return "test"
    if low.startswith("docs/") or low.endswith((".md", ".rst", ".txt")):
        return "docs"
    return "source"


def suggest_files_from_tree(repo: str, default_branch: str, title: str, body: str, tree_paths: list[str], limit: int = 8):
    explicit_paths, explicit_filenames, tokens = _extract_issue_signals(title, body)
    candidates = []

    for path in tree_paths[:2500]:
        low = path.lower()
        if low.startswith(_SKIP_TREE_PREFIXES) or low.endswith(_SKIP_TREE_EXTS):
            continue
        base = low.rsplit("/", 1)[-1]
        stem = base.rsplit(".", 1)[0]
        segments = set(re.split(r"[/._-]+", low)) - {""}
        role = _classify_tree_path(path)

        pts = 0
        reasons = []
        if low in explicit_paths or any(low.endswith("/" + ep) for ep in explicit_paths):
            pts += 50
            reasons.append("Path referenced directly in issue text")
        if base in explicit_filenames:
            pts += 35
            reasons.append(f"Filename '{base}' mentioned in issue")

        matched_tokens = sorted(t for t in tokens if t in segments)
        if matched_tokens:
            pts += min(36, 12 * len(matched_tokens))
            reasons.append("Matches keywords: " + ", ".join(matched_tokens[:4]))

        if pts > 0:
            candidates.append(
                {
                    "path": path,
                    "role": role,
                    "stem": stem,
                    "score": pts,
                    "reasons": reasons,
                }
            )

    source_docs = sorted(
        [c for c in candidates if c["role"] != "test"],
        key=lambda x: x["score"],
        reverse=True,
    )[:6]
    top_stems = {c["stem"] for c in source_docs[:4] if len(c["stem"]) >= 3 and c["stem"] not in {"index", "main", "init", "__init__"}}

    # Also locate paired test files for the top suggested source files even if test names weren't in issue text
    by_path = {c["path"]: c for c in candidates}
    if top_stems:
        for path in tree_paths[:2500]:
            low = path.lower()
            if low.startswith(_SKIP_TREE_PREFIXES) or low.endswith(_SKIP_TREE_EXTS):
                continue
            if _classify_tree_path(path) != "test":
                continue
            base = low.rsplit("/", 1)[-1]
            stem = base.rsplit(".", 1)[0]
            matched_stems = sorted(s for s in top_stems if s in stem or f"/{s}/" in f"/{low}")
            if matched_stems:
                entry = by_path.get(path)
                reason = f"Likely test coverage for '{matched_stems[0]}'"
                if entry:
                    entry["score"] += 25
                    if reason not in entry["reasons"]:
                        entry["reasons"].append(reason)
                else:
                    by_path[path] = {
                        "path": path,
                        "role": "test",
                        "stem": stem,
                        "score": 25,
                        "reasons": [reason],
                    }

    test_files = sorted(
        [c for c in by_path.values() if c["role"] == "test"],
        key=lambda x: x["score"],
        reverse=True,
    )[:4]

    combined = source_docs[:5] + test_files[:3]
    if len(combined) < limit:
        seen = {c["path"] for c in combined}
        extras = sorted(
            [c for c in by_path.values() if c["path"] not in seen],
            key=lambda x: x["score"],
            reverse=True,
        )
        combined.extend(extras[: limit - len(combined)])

    combined.sort(key=lambda x: (x["role"] == "test", -x["score"], x["path"]))
    return [
        {
            "path": c["path"],
            "role": c["role"],
            "score": c["score"],
            "reasons": c["reasons"],
            "github_url": f"https://github.com/{repo}/blob/{quote(default_branch, safe='/')}/{quote(c['path'], safe='/')}",
        }
        for c in combined[:limit]
    ]


async def discover(
    kind,
    language,
    difficulty,
    mode,
    year,
    query,
    token=None,
    sort_by="score",
    hide_stale=False,
    hide_risky=False,
):
    # Search qualifiers are generated from allowlisted choices, and query text is restricted.
    if kind not in TYPES and kind != "All":
        raise HTTPException(400, "Unknown contribution type")
    if language not in LANGS and language != "All":
        raise HTTPException(400, "Unsupported language")
    if difficulty not in DIFFICULTY and difficulty != "All":
        raise HTTPException(400, "Unknown difficulty")
    if mode not in ("general", "gsoc"):
        raise HTTPException(400, "Unknown discovery mode")
    if sort_by not in SORT_OPTIONS:
        raise HTTPException(400, "Unsupported sort option")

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
                "filtered_stale_or_risky": 0,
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

    filtered_stale_or_risky = 0
    if hide_stale or hide_risky:
        kept = []
        for item in items:
            if (hide_stale and item["is_stale"]) or (hide_risky and item["is_risky"]):
                filtered_stale_or_risky += 1
                continue
            kept.append(item)
        items = kept

    if sort_by == "updated":
        items.sort(key=lambda x: x.get("updated") or "", reverse=True)
    elif sort_by == "newest":
        items.sort(key=lambda x: x.get("created") or x.get("updated") or "", reverse=True)
    elif sort_by == "comments_asc":
        items.sort(key=lambda x: (x.get("comments", 0), -x["score"]))
    elif mode == "gsoc":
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
        "filtered_stale_or_risky": filtered_stale_or_risky,
        "sort_by": sort_by,
        "note": (
            "Scores reflect observable signals (labels, description length, assignment, activity) and exclude automated dashboards. "
            "Duplicate PRs, guidelines, maintainer approval, and project-level GSoC eligibility require deep analysis."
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

        # Bounded file & test suggestion from cached recursive git tree (1 GET request, graceful fallback)
        suggested_files = []
        tree_status = "verified"
        default_branch = repository["default_branch"]
        try:
            tree = await gh(
                f"/repos/{repo}/git/trees/{quote(default_branch, safe='')}",
                token,
                client=client,
                params={"recursive": "1"},
            )
            blob_paths = [
                item["path"]
                for item in tree.get("tree", [])
                if item.get("type") == "blob" and item.get("path")
            ]
            suggested_files = suggest_files_from_tree(
                repo, default_branch, i["title"], i.get("body") or "", blob_paths
            )
            if tree.get("truncated"):
                tree_status = "partial_truncated"
        except HTTPException as exc:
            tree_status = "rate_limited" if exc.status_code == 429 else "unavailable"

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
    has_license = bool(repository.get("license"))
    breakdown = score_breakdown(
        i,
        duplicate_prs=linked,
        has_guidelines=bool(guide),
        has_license=has_license,
    )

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
    if not has_license:
        warnings.append("Repository license not detected; verify contribution permissions.")
    if gsoc_match and not gsoc_match.get("is_listed_project"):
        warnings.append(
            "Repository belongs to a GSoC-participating GitHub organization namespace, not a verified individual GSoC project listing."
        )
    if tree_status == "rate_limited":
        warnings.append("Repository file tree skipped due to GitHub rate limit; add file paths manually.")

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
        "created": i.get("created_at"),
        "updated": i.get("updated_at"),
        "comments_count": i.get("comments", 0),
        "default_branch": default_branch,
        "stars": repository.get("stargazers_count", 0),
        "language": repository.get("language"),
        "license": license_obj.get("spdx_id") or license_obj.get("name"),
        "gsoc": gsoc_match,
        "labels": labels(i),
        "assigned": bool(i.get("assignees")),
        "automated_dashboard": automated,
        "duplicate_prs": linked,
        "suggested_files": suggested_files,
        "tree_status": tree_status,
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
        "score": breakdown["score"],
        "score_reasons": breakdown["reasons"],
        "risk_flags": breakdown["risk_flags"],
        "activity": breakdown["activity"],
        "checks": {
            "assignment": "risk_assigned" if i.get("assignees") else "verified_clear",
            "duplicate_prs": (
                "risk_found"
                if linked
                else ("partial_search_limited" if search_limited else "verified_clear")
            ),
            "guidelines": "verified_found" if guide else "missing_not_found",
            "ai_policy": (
                "warning_mentions_ai"
                if ai_policy_warning
                else ("verified_checked" if guide else "not_checked")
            ),
            "license": "verified_present" if has_license else "missing_not_detected",
            "gsoc": (
                "verified_listed_repo"
                if (gsoc_match and gsoc_match.get("is_listed_project"))
                else ("org_only_unverified_project" if gsoc_match else "none")
            ),
            "maintainer_approval": "unverified",
        },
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
