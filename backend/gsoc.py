# Curated subset; only explicitly verified organizations and their public GitHub namespaces.
# Official archive links establish organization participation, not that every repository is a GSoC project.
# 2027 organizations are not announced yet and are never assumed prematurely.
ORGS = [
    {
        "name": "Django Software Foundation",
        "owner": "django",
        "years": [2024, 2025, 2026],
        "umbrella": False,
        "listed_repos": ["django/django"],
    },
    {
        "name": "Apache Software Foundation",
        "owner": "apache",
        "years": [2024, 2025, 2026],
        "umbrella": True,
        "listed_repos": [],
    },
    {
        "name": "Wagtail",
        "owner": "wagtail",
        "years": [2025, 2026],
        "umbrella": False,
        "listed_repos": ["wagtail/wagtail", "wagtail/wagtail-localize"],
    },
    {
        "name": "CircuitVerse",
        "owner": "CircuitVerse",
        "years": [2024, 2026],
        "umbrella": False,
        "listed_repos": ["CircuitVerse/CircuitVerse"],
    },
    {
        "name": "Jenkins",
        "owner": "jenkinsci",
        "years": [2025],
        "umbrella": True,
        "listed_repos": [],
    },
    {
        "name": "webpack",
        "owner": "webpack",
        "years": [2026],
        "umbrella": False,
        "listed_repos": ["webpack/webpack"],
    },
    {
        "name": "Project Mesa",
        "owner": "mesa",
        "years": [2026],
        "umbrella": False,
        "listed_repos": ["mesa/mesa", "mesa/mesa-geo"],
    },
    {
        "name": "Zulip",
        "owner": "zulip",
        "years": [2026],
        "umbrella": False,
        "listed_repos": ["zulip/zulip"],
    },
]

UNANNOUNCED_YEARS = [2027]


def _build_repo_classification(org: dict, repo: str | None, year: int | None = None):
    listed = {r.lower() for r in org.get("listed_repos", [])}
    is_listed = bool(repo and repo.lower() in listed)
    year_tag = f"GSoC {year}" if year else "GSoC"
    if is_listed:
        return {
            "is_listed_project": True,
            "match_type": "listed_project",
            "badge_label": f"{year_tag} Listed Project Repo",
            "disclaimer": (
                "Matches a curated primary project repository for this mentoring organization; "
                "verify specific project ideas and mentor availability in the official GSoC archive."
            ),
        }
    return {
        "is_listed_project": False,
        "match_type": "org_repo",
        "badge_label": f"Org Namespace Only ({year_tag})",
        "disclaimer": (
            "Ordinary repository under a GSoC-participating organization namespace; "
            "NOT verified as an individual GSoC project listing."
        ),
    }


def membership(owner, year, repo=None):
    org = next(
        (
            o
            for o in ORGS
            if o["owner"].lower() == owner.lower() and year in o["years"]
        ),
        None,
    )
    if not org:
        return None
    classification = _build_repo_classification(org, repo, year=year)
    return {
        **org,
        **classification,
        "source": f"https://summerofcode.withgoogle.com/programs/{year}/organizations",
    }


def gsoc_info(owner, repo=None):
    org = next((o for o in ORGS if o["owner"].lower() == owner.lower()), None)
    if not org:
        return None
    classification = _build_repo_classification(org, repo)
    return {
        **org,
        **classification,
        "sources": [
            {"year": y, "url": f"https://summerofcode.withgoogle.com/programs/{y}/organizations"}
            for y in sorted(org["years"], reverse=True)
        ],
    }
