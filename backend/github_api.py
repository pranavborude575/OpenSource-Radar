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

WAITING_LABELS_RE = re.compile(
    r"(?:waiting[-_ ]for[-_ ]maintainer|waiting[-_ ]for[-_ ]triage|needs[-_ ]triage|"
    r"needs[-_ ]approval|approval[-_ ]needed|waiting[-_ ]for[-_ ]approval|"
    r"needs[-_ ]discussion|needs[-_ ]design|design[-_ ]needed|waiting[-_ ]for[-_ ]feedback|"
    r"status[:/ ]?waiting|status[:/ ]?triage|\brfc\b)",
    re.I,
)

BLOCKED_LABELS_RE = re.compile(
    r"(?:\bblocked\b|\bstatus(?:blocked|claimed)\b|\bon[-_ ]hold\b|"
    r"\bdo[-_ ]not[-_ ]merge\b|\bclaimed\b|\bin[-_ ]progress\b|"
    r"\bwork[-_ ]in[-_ ]progress\b|\bwip\b)",
    re.I,
)

NEGATED_BLOCKED_LABEL_RE = re.compile(
    r"\b(?:(?:un|not)[-_ ]+(?:blocked|claimed)|"
    r"not[-_ ]+(?:on[-_ ]+hold|in[-_ ]+progress))\b",
    re.I,
)

DESIGN_LABEL_RE = re.compile(r"(?:needs[-_ ]discussion|needs[-_ ]design|design[-_ ]needed|\brfc\b)", re.I)

CLAIM_COMMENT_RE = re.compile(
    r"\b(?:i(?:'m| am| will|'ll)\s+(?:working on|take|pick up|handle|fix)|"
    r"working on (?:this|a fix|a pr)|taking this|can i (?:work on|take) this|"
    r"opened a pr|submitted a pr)\b",
    re.I,
)

DESIGN_COMMENT_RE = re.compile(
    r"\b(?:needs? (?:design|discussion|clarification|consensus|rfc)|"
    r"waiting for (?:maintainer|approval|feedback|review)|"
    r"still (?:deciding|discussing)|hold off|not ready for (?:a )?pr)\b",
    re.I,
)

AI_POLICY_RE = re.compile(
    r"AI[- ]generated|artificial intelligence|AI tools?|no AI|LLM|Copilot|ChatGPT|Claude|generative AI",
    re.I,
)

_CONTRIBUTING_CANDIDATES = [
    "CONTRIBUTING.md",
    ".github/CONTRIBUTING.md",
    "docs/CONTRIBUTING.md",
    "CONTRIBUTING.rst",
    "CONTRIBUTING.adoc",
    "CONTRIBUTING.txt",
]

_AI_POLICY_CANDIDATES = [
    "AGENTS.md",
    ".github/AGENTS.md",
    ".github/copilot-instructions.md",
    "CLAUDE.md",
    "AI_POLICY.md",
]

_SUPPLEMENTAL_DOC_CANDIDATES = [
    ".github/PULL_REQUEST_TEMPLATE.md",
    "README.md",
    "README.rst",
]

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


_BROAD_GITHUB_SCOPES = frozenset(
    {"repo", "public_repo", "delete_repo", "repo:status", "repo_deployment", "security_events"}
)


def parse_oauth_scopes(raw_scope: str | None) -> set[str]:
    if not raw_scope or not isinstance(raw_scope, str):
        return set()
    return {part.strip().lower() for part in re.split(r"[\s,]+", raw_scope) if part.strip()}


def has_disallowed_github_scope(scopes: set[str]) -> bool:
    for sc in scopes:
        if sc in _BROAD_GITHUB_SCOPES or sc.startswith(("repo:", "write:", "admin:")):
            return True
    return False


def clear_cache():
    _CACHE.clear()


def _cache_key(method: str, path: str, params: dict | None):
    raw_tok = os.getenv("GITHUB_TOKEN") or ""
    tok_tag = hashlib.sha256(raw_tok.encode("utf-8")).hexdigest()[:32] if raw_tok else "anon"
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
    # Never share or store per-user OAuth token responses in the process-wide cache.
    allow_cache = (
        method == "GET"
        and not nocache
        and not token
        and not path.startswith("/user")
        and not os.getenv("RADAR_DISABLE_CACHE")
    )
    key = _cache_key(method, path, params) if allow_cache else None
    if key:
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
        if token and path == "/user":
            hdr_scopes = parse_oauth_scopes(response.headers.get("X-OAuth-Scopes"))
            if has_disallowed_github_scope(hdr_scopes):
                raise HTTPException(
                    403,
                    "GitHub granted unexpectedly broad repository scope (repo/public_repo). "
                    "Revoke older broad authorization in GitHub Settings -> Applications -> Authorized OAuth Apps and retry with read:user.",
                )
        if response.status_code >= 400:
            if response.status_code == 401:
                raise HTTPException(
                    401,
                    "GitHub authorization failed (401). Your GitHub token may have been revoked — reconnect GitHub in Settings.",
                    headers={"X-Radar-Auth-Error": "github_token"},
                )
            is_rate = response.status_code == 429 or (
                response.status_code == 403
                and (
                    response.headers.get("X-RateLimit-Remaining") == "0"
                    or "rate limit" in response.text.lower()
                )
            )
            status = 429 if response.status_code in (403, 429) else response.status_code
            detail = (
                "GitHub API rate limit reached. Connect GitHub (or configure GITHUB_TOKEN in backend/.env) for higher limits."
                if is_rate
                else f"GitHub request failed: {response.status_code}. Check rate limits, visibility or permissions."
            )
            raise HTTPException(status, detail)
        data = response.json()
        if key:
            if len(_CACHE) >= _CACHE_MAX_ENTRIES:
                _CACHE.clear()
            _CACHE[key] = (time.monotonic(), data)
        return data

    if client is not None:
        return await _send(client)
    async with httpx.AsyncClient(base_url="https://api.github.com", timeout=25) as own_client:
        return await _send(own_client)


def verify_public_repo_metadata(repository: object) -> dict:
    """Fail closed unless repository metadata explicitly proves public visibility."""
    if not isinstance(repository, dict):
        raise HTTPException(403, "Only verified public repositories are accessible through OpenSource Radar.")
    if repository.get("private") is not False or repository.get("visibility") != "public":
        raise HTTPException(
            403,
            "Private, internal, or unverified-visibility repositories are not accessible through OpenSource Radar.",
        )
    return repository


async def ensure_public_repo(
    repo: str,
    token: str | None = None,
    client: httpx.AsyncClient | None = None,
    gh_fn=None,
) -> dict:
    """Verify repository is public via a fresh, non-cached GitHub metadata lookup."""
    clean_repo = safe_repo(repo)
    caller = gh_fn or gh
    repository = await caller(f"/repos/{clean_repo}", token, client=client, nocache=True)
    return verify_public_repo_metadata(repository)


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


def _is_blocked_label(label: str) -> bool:
    normalized = re.sub(r"[-_]+", " ", label)
    unnegated = NEGATED_BLOCKED_LABEL_RE.sub(" ", normalized)
    return bool(BLOCKED_LABELS_RE.search(unnegated))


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


def _scan_comments_for_signals(comments: list[dict]):
    claimed = []
    unresolved_design = []
    for c in comments:
        author = (c.get("user") or {}).get("login") or "ghost"
        body = c.get("body") or ""
        url = c.get("html_url") or ""
        if not body.strip():
            continue
        m_claim = CLAIM_COMMENT_RE.search(body)
        if m_claim and len(claimed) < 3:
            claimed.append(
                {
                    "author": author,
                    "excerpt": body.strip()[:220],
                    "match": m_claim.group(0),
                    "url": url,
                }
            )
        m_design = DESIGN_COMMENT_RE.search(body)
        if m_design and len(unresolved_design) < 3:
            unresolved_design.append(
                {
                    "author": author,
                    "excerpt": body.strip()[:220],
                    "match": m_design.group(0),
                    "url": url,
                }
            )
    return claimed, unresolved_design


def compute_eligibility(
    *,
    basis: str,
    state: str,
    assigned: bool,
    automated: bool,
    risk_flags: list[str],
    duplicate_prs: list | None = None,
    search_limited: bool = False,
    primary_contributing_found: bool | None = None,
    has_any_guidelines: bool | None = None,
    ai_policy_warning: bool = False,
    has_license: bool | None = None,
    claimed_in_comments: list | None = None,
    unresolved_design_signals: list | None = None,
):
    reasons = []
    flag_set = set(risk_flags)

    if state != "open":
        reasons.append({"kind": "blocker", "source": "issue", "summary": f"Issue state is '{state}', not open."})
    if automated:
        reasons.append({"kind": "blocker", "source": "issue", "summary": "Automated maintenance or bot dashboard detected."})
    if assigned:
        reasons.append({"kind": "blocker", "source": "issue", "summary": "Issue is already assigned to a contributor."})
    if "blocked_label" in flag_set:
        reasons.append({"kind": "blocker", "source": "label", "summary": "Blocked, claimed, or WIP label detected."})
    if "discouraging_label" in flag_set:
        reasons.append({"kind": "blocker", "source": "label", "summary": "Discouraging label (wontfix/invalid/duplicate) present."})
    if duplicate_prs:
        reasons.append({
            "kind": "blocker",
            "source": "pr_search",
            "summary": f"{len(duplicate_prs)} open pull request(s) already reference or link this issue.",
        })

    if reasons:
        return {
            "status": "blocked",
            "label": "Blocked",
            "basis": basis,
            "reasons": reasons,
        }

    if "waiting_maintainer" in flag_set:
        reasons.append({
            "kind": "review",
            "source": "label",
            "summary": "Waiting for maintainer triage or approval; do not implement until maintainers confirm.",
        })
    if "unresolved_design" in flag_set or unresolved_design_signals:
        reasons.append({
            "kind": "review",
            "source": "comments" if unresolved_design_signals else "label",
            "summary": "Unresolved design discussion or RFC signal detected.",
        })
    if claimed_in_comments:
        reasons.append({
            "kind": "review",
            "source": "comments",
            "summary": f"Comment thread suggests a contributor may be working on this ({claimed_in_comments[0]['author']}).",
        })
    if "high_discussion" in flag_set:
        reasons.append({
            "kind": "review",
            "source": "comments",
            "summary": "High comment count; review thread for scope changes or blockers.",
        })
    if "stale" in flag_set:
        reasons.append({
            "kind": "review",
            "source": "issue",
            "summary": "Issue has been inactive >180 days; confirm with maintainers that it is still relevant.",
        })
    if "empty_body" in flag_set:
        reasons.append({
            "kind": "review",
            "source": "issue",
            "summary": "Empty issue description; verify reproduction details manually.",
        })

    if basis == "discovery_heuristic_only":
        reasons.append({
            "kind": "missing",
            "source": "discovery",
            "summary": "Initial heuristic only — duplicate PRs, comments, guidelines, license, and maintainer approval have not been checked yet.",
        })
        return {
            "status": "needs_review",
            "label": "Needs Review (Heuristic Only)",
            "basis": basis,
            "reasons": reasons,
        }

    # Deep analysis checks
    if search_limited:
        reasons.append({
            "kind": "missing",
            "source": "pr_search",
            "summary": "GitHub Search API rate limit reached; duplicate PR scan used timeline + latest 50 open PRs only.",
        })
    if not has_any_guidelines:
        reasons.append({
            "kind": "missing",
            "source": "guidelines",
            "summary": "No CONTRIBUTING, AGENTS.md, or README policy documentation discovered.",
        })
    elif not primary_contributing_found:
        reasons.append({
            "kind": "review",
            "source": "guidelines",
            "summary": "No dedicated CONTRIBUTING file found; review discovered README/AGENTS policy manually.",
        })
    if ai_policy_warning:
        reasons.append({
            "kind": "review",
            "source": "guidelines",
            "summary": "Repository documentation mentions AI/LLM tools; verify exact maintainer policy before assisted work.",
        })
    if not has_license:
        reasons.append({
            "kind": "missing",
            "source": "repo",
            "summary": "Repository license metadata was not detected.",
        })

    if reasons:
        return {
            "status": "needs_review",
            "label": "Needs Review",
            "basis": basis,
            "reasons": reasons,
        }

    return {
        "status": "potentially_eligible",
        "label": "Potentially Eligible (Approval Unverified)",
        "basis": basis,
        "reasons": [
            {
                "kind": "verified",
                "source": "deep_analysis",
                "summary": "Open, unassigned, no linked/open PRs found, CONTRIBUTING and license verified present.",
            },
            {
                "kind": "missing",
                "source": "issue",
                "summary": "Maintainer approval is still unverified; ask before investing major work if uncertain.",
            },
        ],
    }


def score_breakdown(
    issue,
    duplicate_prs: list | None = None,
    has_guidelines: bool | None = None,
    has_license: bool | None = None,
    claimed_in_comments: list | None = None,
    unresolved_design_signals: list | None = None,
):
    raw_labels = labels(issue)
    names = {s.lower() for s in raw_labels}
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

    waiting_matches = [lbl for lbl in raw_labels if WAITING_LABELS_RE.search(lbl)]
    if waiting_matches:
        points -= 20
        risk_flags.append("waiting_maintainer")
        if any(DESIGN_LABEL_RE.search(lbl) for lbl in waiting_matches):
            risk_flags.append("unresolved_design")
        reasons.append(
            {
                "label": "Waiting / approval gate",
                "delta": -20,
                "kind": "risk",
                "evidence": f"Label '{waiting_matches[0]}' indicates maintainer triage/approval needed",
            }
        )

    blocked_matches = [lbl for lbl in raw_labels if _is_blocked_label(lbl)]
    if blocked_matches:
        points -= 25
        risk_flags.append("blocked_label")
        reasons.append(
            {
                "label": "Blocked / claimed label",
                "delta": -25,
                "kind": "risk",
                "evidence": f"Label '{blocked_matches[0]}' indicates blocked or in-progress work",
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

    if claimed_in_comments:
        points -= 20
        risk_flags.append("claimed_in_comments")
        reasons.append(
            {
                "label": "Claimed in comments",
                "delta": -20,
                "kind": "risk",
                "evidence": f"Comment by @{claimed_in_comments[0]['author']} matched '{claimed_in_comments[0]['match']}'",
            }
        )

    if unresolved_design_signals:
        points -= 15
        if "unresolved_design" not in risk_flags:
            risk_flags.append("unresolved_design")
        reasons.append(
            {
                "label": "Unresolved design in comments",
                "delta": -15,
                "kind": "risk",
                "evidence": f"Comment by @{unresolved_design_signals[0]['author']} matched '{unresolved_design_signals[0]['match']}'",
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
    assigned = bool(issue.get("assignees"))
    automated = is_automated_dashboard(issue)
    eligibility = compute_eligibility(
        basis="discovery_heuristic_only",
        state=issue.get("state", "open"),
        assigned=assigned,
        automated=automated,
        risk_flags=breakdown["risk_flags"],
    )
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
        "eligibility": eligibility,
        "checks": {
            "assignment": "risk_assigned" if assigned else "verified_clear",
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
        "assigned": assigned,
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


async def _discover_policy_docs(repo: str, token: str | None, client: httpx.AsyncClient, blob_paths: list[str] | None):
    """Discover CONTRIBUTING, AGENTS/AI policy, PR template, and README docs within bounded lookups."""
    to_fetch: list[tuple[str, str]] = []

    if blob_paths:
        by_lower = {p.lower(): p for p in blob_paths}
        for cand in _CONTRIBUTING_CANDIDATES:
            actual = by_lower.get(cand.lower())
            if actual:
                to_fetch.append((actual, "contributing"))
                break
        for cand in _AI_POLICY_CANDIDATES:
            actual = by_lower.get(cand.lower())
            if actual:
                to_fetch.append((actual, "ai_policy"))
                break
        for cand in _SUPPLEMENTAL_DOC_CANDIDATES:
            actual = by_lower.get(cand.lower())
            if actual and len(to_fetch) < 3:
                to_fetch.append((actual, "supplemental"))
    else:
        # Tree unavailable (e.g. rate limit): bounded probe of canonical docs
        for cand in _CONTRIBUTING_CANDIDATES[:4]:
            to_fetch.append((cand, "contributing"))
        to_fetch.append(("AGENTS.md", "ai_policy"))
        to_fetch.append(("README.md", "supplemental"))

    docs = []
    primary_found = False
    ai_found = False

    for path, kind in to_fetch:
        if kind == "contributing" and primary_found:
            continue
        if kind == "ai_policy" and ai_found:
            continue
        if len(docs) >= 3:
            break
        try:
            f = await gh(f"/repos/{repo}/contents/{quote(path, safe='/')}", token, client=client)
            if isinstance(f, dict) and f.get("content"):
                text = base64.b64decode(f["content"]).decode("utf-8", errors="replace")[:8000]
                mentions_ai = bool(AI_POLICY_RE.search(text))
                docs.append(
                    {
                        "path": path,
                        "url": f["html_url"],
                        "kind": kind,
                        "mentions_ai": mentions_ai,
                        "text": text,
                    }
                )
                if kind == "contributing":
                    primary_found = True
                elif kind == "ai_policy":
                    ai_found = True
        except HTTPException as exc:
            if exc.status_code not in (404, 429):
                raise

    if not docs:
        return None, False, False

    primary = next((d for d in docs if d["kind"] == "contributing"), docs[0])
    combined_text = "\n\n---\n\n".join(f"[{d['path']} ({d['kind']})]\n{d['text']}" for d in docs)[:12000]
    ai_policy_warning = any(d["mentions_ai"] for d in docs)

    guide = {
        "path": primary["path"],
        "url": primary["url"],
        "kind": primary["kind"],
        "primary_contributing_found": primary_found,
        "text": combined_text,
        "sources": [
            {
                "path": d["path"],
                "url": d["url"],
                "kind": d["kind"],
                "mentions_ai": d["mentions_ai"],
            }
            for d in docs
        ],
    }
    return guide, primary_found, ai_policy_warning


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
            "Initial scores are heuristics only and never imply maintainer approval or GSoC project eligibility. "
            "Run deep analysis to verify duplicate PRs, comments, guidelines, and license."
        ),
        "query": " ".join(parts),
    }


async def analyze(repo, number, token=None):
    repo = safe_repo(repo)
    if number < 1:
        raise HTTPException(400, "Invalid issue number")

    async with httpx.AsyncClient(base_url="https://api.github.com", timeout=25) as client:
        # Guard repository visibility freshly before reading any issue, PR, tree, or content.
        repository = await ensure_public_repo(repo, token, client=client)
        i = await gh(f"/repos/{repo}/issues/{number}", token, client=client)
        if "pull_request" in i:
            raise HTTPException(400, "Expected an issue, not a pull request")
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

        # Bounded git tree lookup used for both file/test suggestions and zero-404 guideline/policy discovery
        suggested_files = []
        blob_paths = None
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

        guide, primary_contributing_found, ai_policy_warning = await _discover_policy_docs(
            repo, token, client, blob_paths
        )

    comments_list = comments if isinstance(comments, list) else []
    claimed_in_comments, unresolved_design_signals = _scan_comments_for_signals(comments_list)

    automated = is_automated_dashboard(i)
    assigned = bool(i.get("assignees"))
    gsoc_match = gsoc_info(repo.split("/")[0], repo=repo)
    has_license = bool(repository.get("license"))
    breakdown = score_breakdown(
        i,
        duplicate_prs=linked,
        has_guidelines=primary_contributing_found,
        has_license=has_license,
        claimed_in_comments=claimed_in_comments,
        unresolved_design_signals=unresolved_design_signals,
    )

    eligibility = compute_eligibility(
        basis="deep_analysis",
        state=i["state"],
        assigned=assigned,
        automated=automated,
        risk_flags=breakdown["risk_flags"],
        duplicate_prs=linked,
        search_limited=search_limited,
        primary_contributing_found=primary_contributing_found,
        has_any_guidelines=bool(guide),
        ai_policy_warning=ai_policy_warning,
        has_license=has_license,
        claimed_in_comments=claimed_in_comments,
        unresolved_design_signals=unresolved_design_signals,
    )

    warnings = []
    if i["state"] != "open":
        warnings.append("Issue is no longer open.")
    if automated:
        warnings.append("Automated or maintenance dashboard issue detected; verify whether human contributions are accepted.")
    if assigned:
        warnings.append("Assigned: contact maintainers before working.")
    if "waiting_maintainer" in breakdown["risk_flags"]:
        warnings.append("Issue carries a waiting-for-maintainer / approval-needed / triage label; wait for maintainer confirmation.")
    if "blocked_label" in breakdown["risk_flags"]:
        warnings.append("Issue carries a blocked / claimed / WIP label.")
    if claimed_in_comments:
        warnings.append(
            f"Comment by @{claimed_in_comments[0]['author']} suggests work may already be underway; verify before coding."
        )
    if unresolved_design_signals:
        warnings.append(
            f"Comment by @{unresolved_design_signals[0]['author']} indicates unresolved design/approval; clarify before implementing."
        )
    if linked:
        warnings.append("Potential duplicate: review linked or matching open pull requests.")
    if search_limited:
        warnings.append(
            "GitHub Search API rate limit reached during duplicate PR scan; checked timeline references and latest 50 open PRs instead."
        )
    if not guide:
        warnings.append("No CONTRIBUTING, AGENTS.md, or README policy documentation found; check repository policies manually.")
    elif not primary_contributing_found:
        warnings.append(
            f"No dedicated CONTRIBUTING file found; showing discovered {guide['path']} documentation instead."
        )
    if ai_policy_warning:
        warnings.append("Repository documentation mentions AI/LLM tools; review the exact policy before assisted work.")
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
        "assigned": assigned,
        "automated_dashboard": automated,
        "duplicate_prs": linked,
        "claimed_in_comments": claimed_in_comments,
        "unresolved_design_signals": unresolved_design_signals,
        "suggested_files": suggested_files,
        "tree_status": tree_status,
        "comments": [
            {
                "author": (c.get("user") or {}).get("login") or "ghost",
                "body": (c.get("body") or "")[:1500],
                "url": c["html_url"],
            }
            for c in comments_list
        ],
        "guidelines": guide,
        "primary_contributing_found": primary_contributing_found,
        "ai_policy_warning": ai_policy_warning,
        "warnings": warnings,
        "score": breakdown["score"],
        "score_reasons": breakdown["reasons"],
        "risk_flags": breakdown["risk_flags"],
        "activity": breakdown["activity"],
        "eligibility": eligibility,
        "checks": {
            "assignment": "risk_assigned" if assigned else "verified_clear",
            "duplicate_prs": (
                "risk_found"
                if linked
                else ("partial_search_limited" if search_limited else "verified_clear")
            ),
            "guidelines": (
                "verified_found"
                if primary_contributing_found
                else ("partial_supplemental" if guide else "missing_not_found")
            ),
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
    requested_branch = safe_branch(branch) if branch else None
    async with httpx.AsyncClient(base_url="https://api.github.com", timeout=25) as client:
        repository = await ensure_public_repo(repo, token, client=client)
        target_branch = safe_branch(requested_branch or repository["default_branch"])
        tree = await gh(
            f"/repos/{repo}/git/trees/{quote(target_branch, safe='')}",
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
        "branch": target_branch,
        "truncated": bool(tree.get("truncated")),
        "files": files[:200],
        "total_matched": len(files),
    }
