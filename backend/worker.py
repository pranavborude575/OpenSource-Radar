import asyncio
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent
load_dotenv(BACKEND_DIR / ".env")
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from celery import Celery
from github_api import discover

app = Celery(
    "radar",
    broker=os.getenv("REDIS_URL", "redis://localhost:6379/0"),
    backend=os.getenv("REDIS_URL", "redis://localhost:6379/0"),
)


@app.task(name="radar.discover_matches")
def discover_matches(filters=None):
    filters = filters or {}
    # Task returns matching public issues; a delivery channel is intentionally not configured by default.
    return asyncio.run(
        discover(
            filters.get("kind", "All"),
            filters.get("language", "All"),
            filters.get("difficulty", "All"),
            filters.get("mode", "general"),
            int(filters.get("year", 2026)),
            filters.get("q", ""),
        )
    )
