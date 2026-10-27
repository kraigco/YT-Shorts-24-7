"""Channel analytics for the dashboard, kept simple: each recent Short's views and likes from YouTube's public RSS
feed (no key, no sign-in), and Gemini's tips and next topics drawn from them.

The feed lists the latest 15 uploads. A channel with no public video yet answers 404 or 500: read as no videos.
"""
import json
import os
import random
import re
import statistics
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone

import pipeline as p

FEED = "https://www.youtube.com/feeds/videos.xml?channel_id={}"
NS = {"a": "http://www.w3.org/2005/Atom", "media": "http://search.yahoo.com/mrss/",
      "yt": "http://www.youtube.com/xml/schemas/2015"}
CACHE_SECONDS = 1800  # the feed is fetched at most every 30 minutes
_feed: dict[str, tuple[float, bytes | None]] = {}  # channel id -> (fetched at, feed body or None)


def configured_channel() -> str:
    """YOUTUBE_CHANNEL_ID from .env, read at call time."""
    return os.environ.get("YOUTUBE_CHANNEL_ID", "").strip()


def _fetch(channel: str) -> bytes | None:
    hit = _feed.get(channel)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    try:
        with urllib.request.urlopen(FEED.format(channel), timeout=20) as resp:
            body = resp.read()
    except OSError:  # HTTPError included: 404/500 until the channel has a public video
        body = None
    _feed[channel] = (time.time(), body)
    return body


def videos(channel_id: str | None = None, now: datetime | None = None) -> list[dict]:
    """The channel's latest Shorts, newest first: id, title, url, published (UTC), views, likes, per_day (views a
    day since posting, the fair way to compare old and new) and format (a pipeline.FORMATS name, from the
    description's last line). [] when the feed is unavailable or no channel is set."""
    channel = channel_id or configured_channel()
    body = _fetch(channel) if channel else None
    try:
        root = ET.fromstring(body) if body else None
    except ET.ParseError:
        root = None
    if root is None:
        return []
    now = now or datetime.now(timezone.utc)
    labels = {f"Format: {f['label']}": name for name, f in p.FORMATS.items()}
    out = []
    for entry in root.findall("a:entry", NS):
        try:
            vid = entry.findtext("yt:videoId", "", NS)
            published = datetime.fromisoformat(entry.findtext("a:published", "", NS)).astimezone(timezone.utc)
            stats = entry.find("media:group/media:community/media:statistics", NS)
            rating = entry.find("media:group/media:community/media:starRating", NS)
            views = int(stats.get("views", 0)) if stats is not None else 0
            days = max((now - published).total_seconds() / 86400, 1 / 24)
            last = (entry.findtext("media:group/media:description", "", NS).strip().splitlines() or [""])[-1].strip()
            out.append({"id": vid, "title": entry.findtext("a:title", "", NS), "url": f"https://youtube.com/shorts/{vid}",
                        "published": published, "views": views,
                        "likes": int(rating.get("count", 0)) if rating is not None else 0, "per_day": views / days,
                        "format": labels.get(last, "facts")})  # every Short before formats was 3 facts
        except (TypeError, ValueError):  # a malformed entry is skipped, not the whole feed
            continue
    return sorted(out, key=lambda v: v["published"], reverse=True)


def summary(vids: list[dict]) -> dict:
    """count, total views, average views, and the best Short by views a day (None with no Shorts)."""
    views = sum(v["views"] for v in vids)
    return {"count": len(vids), "views": views, "avg": views // len(vids) if vids else 0,
            "best": max(vids, key=lambda v: v["per_day"], default=None)}


def format_scores(vids: list[dict], now: datetime | None = None) -> list[dict]:
    """Each format in FORMATS order: format, label, count of scored Shorts and their median views a day (None with
    none). Only Shorts at least 3 days old are scored: younger ones are still in their first push."""
    # ponytail: per_day favours younger Shorts (views slow down with age); the upgrade is each Short's views at a
    # fixed age, from history()/at()
    now = now or datetime.now(timezone.utc)
    old = [v for v in vids if now - v["published"] >= timedelta(days=3)]
    out = []
    for name, f in p.FORMATS.items():
        days = [v["per_day"] for v in old if v.get("format", "facts") == name]
        out.append({"format": name, "label": f["label"], "count": len(days),
                    "median": statistics.median(days) if days else None})
    return out


def pick_format(vids: list[dict], pending: list[str] | tuple = (), rng=random) -> str:
    """The format for the next script. Each gets 3 Shorts first (scored plus pending: made, not yet scored), fewest
    first; then the best median, but 1 time in 4 a random other one, so a flat channel keeps testing."""
    scores = format_scores(vids)
    tried = {s["format"]: s["count"] + pending.count(s["format"]) for s in scores}
    fewest = min(tried, key=tried.get)  # ties: the first in FORMATS order
    if tried[fewest] < 3:
        return fewest
    best = max((s for s in scores if s["median"] is not None), key=lambda s: s["median"], default={"format": fewest})
    if rng.random() < 0.25:
        return rng.choice([f for f in p.FORMATS if f != best["format"]])
    return best["format"]


SUGGEST_PROMPT = """You coach a YouTube Shorts channel for """ + p.AUDIENCE + """, in this niche: {niche}.
Its Shorts are short stories in one of these formats: """ + ", ".join(f["label"] for f in p.FORMATS.values()) + """.
Each has a hook, the narrator's own take, then a follow ask. The channel tests the formats against each other.
Its latest Shorts, newest first (views a day compares old and new fairly):
{table}
Write, in plain American English:
- "tips": 3 to 5 tips on what is working and what to change in the next Shorts (hooks, titles, topics, formats, length),
  each under 25 words, grounded in the numbers above{no_data};
- "topics": 5 new stories in the niche that fit what is working, each one line shaped exactly like
  "Name: one-line hook", where the name is what people search (the creature, place, person or event), under 90
  characters in all, none of them a story already listed above.
Advertiser-friendly topics only: no murders, violent crime or gore, no suicide, abuse or deaths of children, no
recent tragedies, no living private people.
Return only JSON shaped like:
{{"tips": ["..."], "topics": ["Name: one-line hook"]}}"""


def suggest(vids: list[dict], niche: str) -> dict:
    """Gemini's tips on what's working and 5 next topics (topics.txt lines), cached for the day in
    JOBS/.suggestions.json so reloading the page spends no quota. A Gemini error returns it, uncached."""
    key = f"{date.today():%Y-%m-%d}|" + ",".join(v["id"] for v in vids)
    cache = p.JOBS / ".suggestions.json"
    try:
        saved = json.loads(cache.read_text(encoding="utf-8"))
        if saved["key"] == key:
            return saved["result"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    now = datetime.now(timezone.utc)
    table = "\n".join(f"- {v['title']} | {v['views']} views | {v['likes']} likes | {v['per_day']:.0f} views a day | "
                      f"{(now - v['published']).days} days old | format: {p.FORMATS[v.get('format', 'facts')]['label']}"
                      for v in vids) or "- (none yet: no public Short)"
    no_data = "; with no data yet, say so in the first tip and give general advice for the niche" if not vids else ""
    try:
        raw = p.gemini(SUGGEST_PROMPT.format(niche=niche.strip().rstrip(".") or p.DEFAULT_NICHE, table=table,
                                             no_data=no_data), json_mode=True)
        data = json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw))
        tips = [t.strip() for t in data["tips"] if isinstance(t, str) and t.strip()][:5]
        topics = [t.strip() for t in data["topics"] if isinstance(t, str) and ":" in t and "\n" not in t][:5]
        if not tips and not topics:
            raise ValueError("Gemini returned no tips or topics")
    except Exception as e:  # quota, network, a bad reply: shown on the page, tried again next load
        return {"tips": [], "topics": [], "error": str(e)}
    result = {"tips": tips, "topics": topics}
    p.JOBS.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"key": key, "result": result}), encoding="utf-8")
    return result
