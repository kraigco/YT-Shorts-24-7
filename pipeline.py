"""Shorts pipeline steps. Each step reads and writes one job folder: jobs/<date>-<slug>/."""
import json
import os
import re
import urllib.error
import urllib.request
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


SCRIPT_PROMPT = """Write a 130-160 word spoken story about: {topic}
It is the narration for a vertical short video.
- Hook the viewer in the first sentence.
- Plain narration only: no headings, emojis, scene directions or speaker labels.
- No health, financial or legal advice.
- End with one line inviting the viewer to follow for the next story.
Return only the story text."""

SCENES_PROMPT = """Split this exact script into 6 to 8 consecutive scenes of similar length.
Keep the original wording; every sentence must appear in exactly one scene, in order.
For each scene write an image_prompt describing one vertical illustration of that moment, with no text or lettering in the image.
Also write a title (max 70 characters) and 3 to 5 hashtags without the # sign.
Return only JSON shaped like:
{{"title": "...", "hashtags": ["..."], "scenes": [{{"narration": "...", "image_prompt": "..."}}]}}

Script:
{script}"""


def gemini(prompt: str, json_mode: bool = False) -> str:
    model = os.environ.get("GEMINI_MODEL") or "gemini-flash-latest"
    body = {"contents": [{"parts": [{"text": prompt}]}]}
    if json_mode:
        body["generationConfig"] = {"responseMimeType": "application/json"}
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": os.environ["GEMINI_API_KEY"]},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise QuotaError("Gemini free-tier quota hit") from e
        raise RuntimeError(f"Gemini HTTP {e.code}: {e.read()[:500]!r}") from e
    return data["candidates"][0]["content"]["parts"][0]["text"]


def write_script(topic: str) -> str:
    return gemini(SCRIPT_PROMPT.format(topic=topic)).strip()


def parse_scenes(raw: str) -> dict:
    data = json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw))
    if not isinstance(data, dict) or not isinstance(data.get("title"), str) or not data["title"].strip():
        raise ValueError("missing title")
    tags = data.get("hashtags")
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise ValueError("hashtags must be a list of strings")
    scenes = data.get("scenes")
    if not isinstance(scenes, list) or not 6 <= len(scenes) <= 8:
        raise ValueError("need 6 to 8 scenes")
    for s in scenes:
        if not isinstance(s, dict) or not all(isinstance(s.get(k), str) and s[k].strip()
                                              for k in ("narration", "image_prompt")):
            raise ValueError("each scene needs narration and image_prompt")
    return data


def split_scenes(script: str) -> dict:
    try:
        return parse_scenes(gemini(SCENES_PROMPT.format(script=script), json_mode=True))
    except ValueError:
        return parse_scenes(gemini(SCENES_PROMPT.format(script=script), json_mode=True))
