"""Channel analytics for the dashboard, kept simple: each recent Short's views and likes from YouTube's public RSS
feed (no key, no sign-in), and Gemini's tips and next topics drawn from them.

The feed lists the latest 15 uploads. A channel with no public video yet answers 404 or 500: read as no videos. Some
days the feed answers 404 to every try even with Shorts up; then the channel's /shorts page and each Short's watch page
give the same numbers.
"""
import json
import os
import random
import threading
import re
import statistics
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone

import channels
import pipeline as p

# The channel feed fails (HTTP 500) for a channel with only Shorts; its Shorts playlist (UUSH + the id after "UC")
# lists them. Tried in this order.
FEEDS = ("https://www.youtube.com/feeds/videos.xml?channel_id={}",
         "https://www.youtube.com/feeds/videos.xml?playlist_id=UUSH{}")
NS = {"a": "http://www.w3.org/2005/Atom", "media": "http://search.yahoo.com/mrss/",
      "yt": "http://www.youtube.com/xml/schemas/2015"}
CACHE_SECONDS = 1800  # the feed is fetched at most every 30 minutes
TRIES = 6  # attempts per feed: at 1 in 3, six misses in a row is under 1 in 10
_feed: dict[str, tuple[float, bytes | None]] = {}  # channel id -> (fetched at, feed body or None)


def configured_channel(key: str = channels.DEFAULT) -> str:
    """That channel's YouTube id from .env (YOUTUBE_CHANNEL_ID for Lantern Tales), read at call time."""
    return os.environ.get(channels.get(key).id_env, "").strip()


_refreshing: set[str] = set()  # channels being fetched in the background for the home page


def _fetch(channel: str, cached_only: bool = False) -> bytes | None:
    """cached_only (the home page): never wait on YouTube; return what is cached and refresh it in the background."""
    hit = _feed.get(channel)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    if cached_only:
        if channel not in _refreshing:
            _refreshing.add(channel)
            threading.Thread(target=lambda: (_fetch(channel), _refreshing.discard(channel)), daemon=True).start()
        return hit[1] if hit else None
    body = None
    for feed in FEEDS:
        for _ in range(TRIES):  # YouTube's feeds answer 404 to about two requests in three, at random
            try:
                with urllib.request.urlopen(feed.format(channel if "channel_id" in feed else channel[2:]),
                                            timeout=20) as resp:
                    body = resp.read()
                break
            except OSError:  # HTTPError included: 404/500 until the channel has a public video
                continue
        if body:
            break
    if body is None:
        body = _scrape_feed(channel)
    if body is None and hit and hit[1]:  # all failed: keep the last good numbers, try again in a minute
        _feed[channel] = (time.time() - CACHE_SECONDS + 60, hit[1])
        return hit[1]
    _feed[channel] = (time.time(), body)
    if body:
        _record(body)
    return body


WATCH = "https://www.youtube.com/watch?v={}"
SHORTS_PAGE = "https://www.youtube.com/channel/{}/shorts"
BROWSER = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130 Safari/537.36",
           "Accept-Language": "en-US,en;q=0.9"}


def _page(url: str, body: dict | None = None) -> str:
    """A public YouTube page; with body, a JSON POST (the page's own youtubei calls, as comments load)."""
    data, headers = (json.dumps(body).encode(), {**BROWSER, "Content-Type": "application/json"}) if body else (None, BROWSER)
    with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=20) as resp:
        return resp.read().decode("utf-8", "replace")


def _scrape_feed(channel: str) -> bytes | None:
    """The channel's Shorts as a feed body, built from its /shorts page and each Short's watch page (title, views,
    likes, published, description), for the days the real feed answers 404 to everything. The same shape as the
    feed, so _parse, _record and the cache need no changes. None when the channel page is unreachable.
    ponytail: one page per Short (the /shorts page lists about 15), at most every 30 minutes like the feed."""
    try:
        page = _page(SHORTS_PAGE.format(channel))
    except OSError:
        return None
    feed = ET.Element(f"{{{NS['a']}}}feed")
    for vid in dict.fromkeys(re.findall(r'"videoId":"([A-Za-z0-9_-]{11})"', page)):
        try:
            html = _page(WATCH.format(vid))
            start = html.index('"videoDetails":') + len('"videoDetails":')
            d = json.JSONDecoder().raw_decode(html, start)[0]  # the one object, whatever follows it
            published = re.search(r'"publishDate":"([^"]+)"', html).group(1)
        except (OSError, AttributeError, ValueError):  # a private or changed page is skipped, not the channel
            continue
        likes = re.search(r'"likeCount":"(\d+)"', html)
        e = ET.SubElement(feed, f"{{{NS['a']}}}entry")
        ET.SubElement(e, f"{{{NS['yt']}}}videoId").text = vid
        ET.SubElement(e, f"{{{NS['a']}}}title").text = d.get("title", "")
        ET.SubElement(e, f"{{{NS['a']}}}published").text = published
        group = ET.SubElement(e, f"{{{NS['media']}}}group")
        ET.SubElement(group, f"{{{NS['media']}}}description").text = d.get("shortDescription", "")
        community = ET.SubElement(group, f"{{{NS['media']}}}community")
        ET.SubElement(community, f"{{{NS['media']}}}starRating", count=likes.group(1) if likes else "0")
        ET.SubElement(community, f"{{{NS['media']}}}statistics", views=str(d.get("viewCount", 0)))
    return ET.tostring(feed) if len(feed) else None


def _record(body: bytes) -> None:
    """Log each Short's public views at this moment to JOBS/.views.jsonl, so the scorecard can draw how each one
    grew. The feed only tells today's count; this log is the history.
    ponytail: one line per Short per fetch (about 50 KB a day while the dashboard is open); thin it if it gets big."""
    now = time.time()
    lines = "".join(json.dumps({"id": v["id"], "t": round(now), "views": v["views"], "likes": v["likes"]}) + "\n"
                    for v in _parse(body, datetime.now(timezone.utc)))
    try:
        p.JOBS.mkdir(parents=True, exist_ok=True)
        with open(p.JOBS / ".views.jsonl", "a", encoding="utf-8") as f:
            f.write(lines)
    except OSError:  # a full or locked disk costs one point on the curve, never the page
        pass


def history() -> dict[str, list[tuple[float, int]]]:
    """Each Short's logged (unix time, views), oldest first."""
    out: dict[str, list[tuple[float, int]]] = {}
    try:
        with open(p.JOBS / ".views.jsonl", encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                    out.setdefault(r["id"], []).append((float(r["t"]), int(r["views"])))
                except (ValueError, KeyError, TypeError):  # a torn last line: skipped
                    continue
    except OSError:
        pass
    return {k: sorted(v) for k, v in out.items()}


def curve(video: dict, log: dict[str, list[tuple[float, int]]]) -> list[tuple[float, int]]:
    """One Short's (hours since posting, views): 0 at posting, then each logged count."""
    t0 = video["published"].timestamp()
    return [(0.0, 0)] + [((t - t0) / 3600, n) for t, n in log.get(video["id"], []) if t > t0]


def at(points: list[tuple[float, int]], hours: float) -> float | None:
    """Views at this age, read off the curve with straight lines between counts; None past the last count."""
    for (h0, v0), (h1, v1) in zip(points, points[1:]):
        if h0 <= hours <= h1:
            return v0 + (v1 - v0) * (hours - h0) / (h1 - h0) if h1 > h0 else v1
    return None


def typical(curves: list[list[tuple[float, int]]], hours: float) -> float | None:
    """The median Short's views at this age, among the curves that reach it."""
    known = [v for v in (at(c, hours) for c in curves) if v is not None]
    return statistics.median(known) if known else None


def videos(channel_id: str | None = None, now: datetime | None = None, cached_only: bool = False) -> list[dict]:
    """The channel's latest Shorts, newest first: id, title, url, published (UTC), views, likes, per_day (views a
    day since posting, the fair way to compare old and new) and format (a pipeline.FORMATS name, from the
    description's last line). [] when the feed is unavailable or no channel is set."""
    channel = channel_id or configured_channel()
    body = _fetch(channel, cached_only) if channel else None
    return sorted(_parse(body, now or datetime.now(timezone.utc)), key=lambda v: v["published"], reverse=True)


FORMATS_FROM = datetime(2026, 10, 28, tzinfo=timezone.utc)  # every Short before it was 3 facts, without a label


def _parse(body: bytes | None, now: datetime) -> list[dict]:
    try:
        root = ET.fromstring(body) if body else None
    except ET.ParseError:
        root = None
    if root is None:
        return []
    labels = {f"Format: {f['label']}": name for name, f in p.FORMATS.items()}
    # A Short without a "Format:" line is a facts Short only from before the formats; since, it is an episode, one of
    # its Shorts or a skit: no format (None), out of format_scores and pick_format.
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
                        "format": labels.get(last, "facts" if published < FORMATS_FROM else None)})
        except (TypeError, ValueError):  # a malformed entry is skipped, not the whole feed
            continue
    return out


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
Each has a hook that opens a question, a reveal at the end that answers it, the narrator's own take, then a subscribe
ask (never a follow ask). The channel tests the formats against each other.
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


def suggest(vids: list[dict], niche: str, key: str = channels.DEFAULT) -> dict:
    """Gemini's tips on what's working and 5 next topics (topics.txt lines) for that channel, cached for the day in
    its suggestions file (JOBS/.suggestions.json for Lantern Tales) so reloading the page spends no quota. A Gemini
    error returns it, uncached."""
    stamp = f"{date.today():%Y-%m-%d}|" + ",".join(v["id"] for v in vids)
    cache = channels.suggestions_file(channels.get(key))
    try:
        saved = json.loads(cache.read_text(encoding="utf-8"))
        if saved["key"] == stamp:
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
    cache.write_text(json.dumps({"key": stamp, "result": result}), encoding="utf-8")
    return result


IDENTITY = {"shorts": "narrated stories of US cryptids, urban legends, folklore and true mysteries",
            "skit": "stickman comedy skits of harmless pranks between roommates and office coworkers, made for adults"}
NICHE_PROMPT = """You set the niche of a YouTube Shorts channel for """ + p.AUDIENCE + """. It makes {identity},
and always will: its niche line only narrows or tilts that toward what will do best in the coming week.
Today is {today:%A, %B %d, %Y}. Weigh the seasons and holidays of the next three weeks (Halloween, Thanksgiving,
Christmas...): viewers search for them then.
Its niche line now: {niche}
Its latest Shorts, best first (views a day compares old and new fairly):
{table}
{trending}Write 3 to 5 candidate niche lines, the best first; the current one may be among them if it still fits best.
Each is one plain line under 180 characters, like the one now, that follows what the best Shorts above show viewers
want. Advertiser-friendly only: no gore, murders, violent crime, deaths or tragedies.
For each also give "search": 2 to 4 words someone types on YouTube to find a typical Short in it (a creature's,
place's or prank's name), and "score": your honest 0 to 100 estimate of how well Shorts in it would do with these
viewers. Be strict: most score 40 to 75.
Return only JSON shaped like:
[{{"niche": "...", "search": "...", "score": 60}}]"""


def new_niche(key: str, niche: str, today: date | None = None) -> str:
    """This week's niche line for that channel (runner.weekly_niches). Gemini writes 3 to 5 from the channel's own
    numbers, the date and today's top US Google searches; each is scored like a topic (pipeline.blend): Gemini's guess
    with the views of the top YouTube Shorts on its typical search. The best is returned. Those signals fail soft;
    a Gemini error, or a reply with no usable line, raises."""
    ch = channels.get(key)
    if ch.kind == "skit":
        import skit
        default = skit.DEFAULT_NICHE
    else:
        default = p.DEFAULT_NICHE
    channel_id = configured_channel(key)  # none set: no numbers (videos() would read Lantern's instead)
    now = datetime.now(timezone.utc)
    table = "\n".join(f"- {v['title']} | {v['per_day']:.0f} views a day | {(now - v['published']).days} days old"
                      + (f" | format: {p.FORMATS[v.get('format', 'facts')]['label']}" if ch.kind == "shorts" else "")
                      for v in sorted(videos(channel_id) if channel_id else [], key=lambda v: -v["per_day"])
                      ) or "- (none yet: no public Short)"
    hot = p.trending_searches()
    trending = (f"Today's top US Google searches: {'; '.join(hot)}. Lean toward one only where it fits the channel "
                "naturally.\n") if hot else ""
    raw = p.gemini(NICHE_PROMPT.format(identity=IDENTITY[ch.kind], today=today or date.today(),
                                       niche=niche.strip() or default, table=table, trending=trending), json_mode=True)
    items = json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw))
    picks = []  # (line, search, Gemini's score)
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("niche"), str):
            continue
        line, search, guess = " ".join(item["niche"].split()), item.get("search"), item.get("score")
        if 0 < len(line) <= 200:  # the dashboard's box holds 200
            picks.append((line, search.strip() if isinstance(search, str) else "",
                          min(max(guess, 0), 100) if isinstance(guess, (int, float)) else None))
    if not picks:
        raise ValueError("Gemini returned no usable niche line")
    views = p.shorts_views(list(dict.fromkeys(s for _, s, _ in picks if s)))
    return max(picks, key=lambda c: p.blend(c[2], shorts=views.get(c[1])) or 0)[0]  # ties: Gemini's order


# Seed searches for each channel's rivals: plain words its viewers type. ponytail: fixed lists; derive them from the
# niche if they drift from what the channel makes.
RIVAL_QUERIES = {"lantern": ["cryptid", "urban legend", "folklore monster", "scary legend"],
                 "skits": ["prank animation", "stickman animation", "roommate prank", "funny animation"]}
SEARCH_WEEK = "https://www.youtube.com/results?search_query={}&sp=EgIIAw%3D%3D"  # filter: uploaded this week
RIVALS_SECONDS = 6 * 3600  # rivals are looked up at most every 6 hours
_rivals_busy: set[str] = set()  # channels whose rivals are being looked up in the background


def find_rivals(queries: list[str], own: set[str], fetch=_page, now: datetime | None = None,
                per_query: int = 8) -> list[dict]:
    """This week's Shorts (3 minutes or less) that YouTube's public search shows for the queries, from channels not
    in own, most views a day first, at most 10: id, title, channel, views, per_day, published (ISO), url. Each is read
    once from its watch page; a page that won't load or parse is skipped."""
    now = now or datetime.now(timezone.utc)
    ids = []
    for q in queries:
        try:
            ids += re.findall(r'"/shorts/([A-Za-z0-9_-]{11})"', fetch(SEARCH_WEEK.format(urllib.parse.quote(
                f"{q} #shorts"))))[:per_query]
        except OSError:
            continue
    found = []
    for vid in dict.fromkeys(ids):
        try:
            html = fetch(WATCH.format(vid))
            start = html.index('"videoDetails":') + len('"videoDetails":')
            d = json.JSONDecoder().raw_decode(html, start)[0]
            published = datetime.fromisoformat(re.search(r'"publishDate":"([^"]+)"', html).group(1))
        except (OSError, AttributeError, ValueError):
            continue
        if d.get("channelId") in own or int(d.get("lengthSeconds") or 0) > 180:
            continue
        views = int(d.get("viewCount") or 0)
        days = max((now - published).total_seconds() / 86400, 0.25)  # a few hours old: not yet a day's worth
        found.append({"id": vid, "title": d.get("title", ""), "channel": d.get("author", ""), "views": views,
                      "per_day": views / days, "published": published.isoformat(),
                      "url": f"https://youtube.com/shorts/{vid}", "html": html})
    top = sorted(found, key=lambda r: -r["per_day"])[:10]
    for r in top:
        r["comments"] = _comments(r.pop("html"), fetch)
    return top


NEXT = "https://www.youtube.com/youtubei/v1/next?key={}&prettyPrint=false"


def _comments(html: str, fetch=_page) -> list[str]:
    """A watch page's top comments (up to 20), as the page loads them: each of its "watch next" continuations is
    asked in turn until one answers with the comments header, which comes with the first comments. [] when the page
    has none or won't answer."""
    try:
        key = re.search(r'"INNERTUBE_API_KEY":"([^"]+)"', html).group(1)
        version = re.search(r'"INNERTUBE_CLIENT_VERSION":"([^"]+)"', html).group(1)
    except AttributeError:
        return []
    for token in re.findall(r'"continuationCommand":\{"token":"([^"]+)","request":"CONTINUATION_REQUEST_TYPE_WATCH_NEXT"',
                            html)[:6]:
        try:
            answer = fetch(NEXT.format(key), {"context": {"client": {"clientName": "WEB", "clientVersion": version,
                                                                     "hl": "en", "gl": "US"}}, "continuation": token})
        except OSError:
            return []
        if "commentsHeaderRenderer" in answer:
            try:
                return [t for t in _comment_texts(json.loads(answer)) if t][:20]
            except ValueError:
                return []
    return []


def _comment_texts(node):
    """Each comment's text in a youtubei answer: commentEntityPayload.properties.content.content, wherever it sits."""
    if isinstance(node, dict):
        payload = node.get("commentEntityPayload")
        if isinstance(payload, dict):
            yield str(((payload.get("properties") or {}).get("content") or {}).get("content", ""))
        for value in node.values():
            yield from _comment_texts(value)
    elif isinstance(node, list):
        for value in node:
            yield from _comment_texts(value)


def rival_comments(key: str) -> list[str]:
    """The comments on the channel's cached rivals, most views a day first, for Suggest (pipeline.asked_block cleans
    and caps them). Read from the cache only, never fetched: [] until the first look is in."""
    try:
        shorts = json.loads((p.JOBS / f".rivals-{key}.json").read_text(encoding="utf-8"))["shorts"]
    except (OSError, ValueError, KeyError):
        return []
    return [c for r in shorts for c in r.get("comments", [])]


def rivals(key: str, wait: bool = False) -> list[dict]:
    """The channel's rising rivals (find_rivals with its RIVAL_QUERIES, our channels left out), cached in
    JOBS/.rivals-<key>.json for RIVALS_SECONDS (10 minutes when the look found none). The home page never waits: it
    gets the cache, [] at first, while a fresh look runs in the background; wait looks first when the cache is stale."""
    path = p.JOBS / f".rivals-{key}.json"
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cached = {"at": 0, "shorts": []}
    if time.time() - cached["at"] < RIVALS_SECONDS:
        return cached["shorts"]

    def look(find=find_rivals) -> list[dict]:  # bound now, so a look still running uses what was set when it began
        try:
            own = {c for c in (configured_channel(k) for k in channels.CHANNELS) if c}
            shorts = find(RIVAL_QUERIES[key], own)
            at = time.time() if shorts else time.time() - RIVALS_SECONDS + 600
            path.write_text(json.dumps({"at": at, "shorts": shorts}), encoding="utf-8")
            return shorts
        finally:
            _rivals_busy.discard(key)
    if key in _rivals_busy:
        return cached["shorts"]
    _rivals_busy.add(key)
    if wait:
        return look()
    threading.Thread(target=look, daemon=True).start()
    return cached["shorts"]


CHANNEL_PAGE = "https://www.youtube.com/channel/{}"
SUBS = re.compile(r'"content":"([\d.,]+[KMB]?) subscribers?"')  # the header's metadata row: "28", "1.2K"
_subs: dict[str, tuple[float, str]] = {}  # channel id -> (looked at, count as YouTube shows it)


def subscribers(channel: str, wait: bool = False) -> str:
    """The channel's subscribers as YouTube shows them publicly (rounded: "1.2K"), from its channel page; "" until
    the first look. Like the feed, looked at most every 30 minutes; the home page never waits: it gets the last count
    while a fresh look runs in the background."""
    at, count = _subs.get(channel, (0.0, ""))
    if time.time() - at < CACHE_SECONDS:
        return count
    _subs[channel] = (time.time(), count)  # one look at a time

    def look() -> None:
        try:
            _subs[channel] = (time.time(), SUBS.search(_page(CHANNEL_PAGE.format(channel))).group(1))
        except (OSError, AttributeError):  # offline or a changed page: the last count stays, tried again in a minute
            _subs[channel] = (time.time() - CACHE_SECONDS + 60, count)
    if wait:
        look()
    else:
        threading.Thread(target=look, daemon=True).start()
    return _subs[channel][1]
