"""Shorts pipeline steps. Each step reads and writes one job folder: jobs/<date>-<slug>/."""
import os
import re
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
JOBS = ROOT / "jobs"
STATUSES = ("drafted", "script_ok", "images_ok", "rendered", "done", "rejected")


class QuotaError(Exception):
    """A free-tier quota is used up; retry on the next daily run."""


def load_env(path: Path = ROOT / ".env") -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].rstrip("-")
    return slug or "untitled"


def new_job(topic: str, today: date | None = None) -> Path:
    base = JOBS / f"{(today or date.today()):%Y-%m-%d}-{slugify(topic)}"
    job, n = base, 1
    while job.exists():
        n += 1
        job = base.with_name(f"{base.name}-{n}")
    job.mkdir(parents=True)
    (job / "topic.txt").write_text(topic, encoding="utf-8")
    set_status(job, "drafted")
    return job


def get_status(job: Path) -> str:
    return (job / "status").read_text(encoding="utf-8").strip()


def set_status(job: Path, status: str) -> None:
    if status not in STATUSES:
        raise ValueError(f"unknown status: {status}")
    (job / "status").write_text(status, encoding="utf-8")
