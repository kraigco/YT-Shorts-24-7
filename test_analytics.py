import io, json, os, tempfile, urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import analytics
import pipeline

NOW = datetime(2026, 10, 27, 12, tzinfo=timezone.utc)
FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/"
      xmlns="http://www.w3.org/2005/Atom">
 <entry><yt:videoId>old1</yt:videoId><title>Mothman: the bridge omen</title>
  <published>2026-10-23T12:00:00+00:00</published>
  <media:group><media:description>Mothman, Point Pleasant.

Voice: x
Format: POV
</media:description><media:community><media:starRating count="40" average="5.00" min="1" max="5"/>
   <media:statistics views="2000"/></media:community></media:group></entry>
 <entry><yt:videoId>new1</yt:videoId><title>Jersey Devil: the 13th child</title>
  <published>2026-10-27T11:30:00+00:00</published>
  <media:group><media:community><media:starRating count="3" average="5.00" min="1" max="5"/>
   <media:statistics views="90"/></media:community></media:group></entry>
</feed>"""


def stub_feed(result):
    """urlopen stand-in: returns the feed bytes, or raises the given error; counts calls. JOBS goes to a temp folder,
    so the views log is never the real one."""
    calls = []
    def urlopen(url, timeout=None):
        calls.append(url)
        if isinstance(result, BaseException):
            raise result
        return io.BytesIO(result.encode())
    analytics._feed.clear()
    orig = (analytics.urllib.request.urlopen, pipeline.JOBS)
    analytics.urllib.request.urlopen, pipeline.JOBS = urlopen, Path(tempfile.mkdtemp())
    def restore():
        analytics.urllib.request.urlopen, pipeline.JOBS = orig
    return calls, restore


def test_videos_from_feed():
    calls, restore = stub_feed(FEED)
    try:
        vids = analytics.videos("UCx", now=NOW)
        assert analytics.videos("UCx", now=NOW) == vids and len(calls) == 1  # cached for 30 minutes
    finally:
        restore()
    assert [v["id"] for v in vids] == ["new1", "old1"]  # newest first
    new, old = vids
    assert old["views"] == 2000 and old["likes"] == 40 and old["per_day"] == 500  # 2000 views over 4 days
    assert new["per_day"] == 90 * 24  # under an hour old counts as an hour, not a near-zero divisor
    assert new["url"] == "https://youtube.com/shorts/new1" and new["published"].tzinfo is not None
    assert "UCx" in calls[0]


def test_no_feed_means_no_videos():
    # A channel with no public Short answers 500; no channel id means nothing to fetch.
    calls, restore = stub_feed(urllib.error.HTTPError("u", 500, "Server Error", {}, None))
    orig = os.environ.pop("YOUTUBE_CHANNEL_ID", None)
    try:
        assert analytics.videos("UCx", now=NOW) == [] and analytics.videos(now=NOW) == []
        assert len(calls) == 2 * analytics.TRIES and calls[-1].endswith("playlist_id=UUSHx")  # then the Shorts one
        # a feed that worked before and fails now keeps its last numbers instead of going blank
        analytics._feed["UCz"] = (0.0, FEED.encode())
        assert len(analytics.videos("UCz", now=NOW)) == 2
        analytics._feed.clear()
        analytics.urllib.request.urlopen = lambda url, timeout=None: io.BytesIO(b"<not xml")
        assert analytics.videos("UCy", now=NOW) == []
    finally:
        restore()
        if orig is not None: os.environ["YOUTUBE_CHANNEL_ID"] = orig


def test_each_fetch_logs_views_and_curves_read_them():
    calls, restore = stub_feed(FEED)
    try:
        analytics.videos("UCx", now=NOW)
        analytics.videos("UCx", now=NOW)  # from the cache: not logged again
        with open(pipeline.JOBS / ".views.jsonl", "a", encoding="utf-8") as f:
            f.write('{"id": "old1", "t": 1')  # a torn last line is skipped
        log = analytics.history()
    finally:
        restore()
    assert sorted(log) == ["new1", "old1"] and [n for _, n in log["old1"]] == [2000] and log["new1"][0][1] == 90
    t0 = datetime(2026, 10, 1, tzinfo=timezone.utc)
    hour = 3600
    a = {"id": "a", "published": t0}
    log = {"a": [(t0.timestamp() + 24 * hour, 100), (t0.timestamp() + 48 * hour, 300)],
           "b": [(t0.timestamp() + 24 * hour, 500)]}
    c = analytics.curve(a, log)
    assert c == [(0.0, 0), (24.0, 100), (48.0, 300)]  # starts at 0 views when posted
    assert analytics.at(c, 12) == 50 and analytics.at(c, 36) == 200 and analytics.at(c, 49) is None
    b = analytics.curve({"id": "b", "published": t0}, log)
    assert analytics.typical([c, b], 24) == 300 and analytics.typical([c, b], 36) == 200  # b stops at 24 h
    assert analytics.typical([c, b], 99) is None and analytics.curve({"id": "z", "published": t0}, log) == [(0.0, 0)]


def test_summary():
    calls, restore = stub_feed(FEED)
    try:
        s = analytics.summary(analytics.videos("UCx", now=NOW))
    finally:
        restore()
    assert s["count"] == 2 and s["views"] == 2090 and s["avg"] == 1045 and s["best"]["id"] == "new1"
    assert analytics.summary([]) == {"count": 0, "views": 0, "avg": 0, "best": None}


def test_formats_scored_and_picked():
    # A Short's format is its description's last line (none: 3 facts, like every Short before formats). Shorts under
    # 3 days old are still in their first push: not scored. Each format gets 3 Shorts first, fewest first (pending
    # ones count); then the best median, with 1 pick in 4 trying another format.
    calls, restore = stub_feed(FEED)
    try:
        vids = analytics.videos("UCx", now=NOW)
    finally:
        restore()
    assert [v["format"] for v in vids] == ["facts", "pov"]
    assert [(s["format"], s["count"], s["median"]) for s in analytics.format_scores(vids, now=NOW)] == [
        ("facts", 0, None), ("story", 0, None), ("pov", 1, 500), ("theories", 0, None)]
    aged = datetime.now(timezone.utc) - timedelta(days=5)
    vids = [{"format": f, "per_day": d, "published": aged}
            for f, d in [("facts", 100)] * 3 + [("story", 50)] * 3 + [("pov", 400)] * 3 + [("theories", 10)] * 2]
    keep = SimpleNamespace(random=lambda: 0.9, choice=lambda xs: xs[-1])
    other = SimpleNamespace(random=lambda: 0.1, choice=lambda xs: xs[-1])
    assert analytics.pick_format(vids, rng=keep) == "theories"  # under 3 Shorts: tried first
    assert analytics.pick_format(vids, pending=["theories"], rng=keep) == "pov"  # all tried: the best median
    assert analytics.pick_format(vids, pending=["theories"], rng=other) == "theories"  # 1 in 4: another format
    assert analytics.pick_format([], pending=["facts"]) == "story"  # fewest first, ties in FORMATS order


def test_suggest_caches_for_the_day_and_never_caches_errors():
    orig = (pipeline.JOBS, pipeline.gemini)
    asked = []
    reply = json.dumps({"tips": ["Questions in titles win.", "Keep it under 30 s."],
                        "topics": ["Bell Witch: a voice that cursed a Tennessee farm", "no colon here"]})
    try:
        pipeline.JOBS = Path(tempfile.mkdtemp())
        pipeline.gemini = lambda prompt, json_mode=False: (_ for _ in ()).throw(RuntimeError("Gemini HTTP 429"))
        failed = analytics.suggest([], "US cryptids")
        assert failed["tips"] == [] and "429" in failed["error"] and not (pipeline.JOBS / ".suggestions.json").exists()
        pipeline.gemini = lambda prompt, json_mode=False: asked.append(prompt) or reply
        vids = [{"id": "a1", "title": "Mothman: omen", "views": 900, "likes": 9, "per_day": 300.0,
                 "published": datetime.now(timezone.utc) - timedelta(days=3)}]
        first = analytics.suggest(vids, "US cryptids")
        assert analytics.suggest(vids, "US cryptids") == first and len(asked) == 1  # second load: from the cache
        assert first["topics"] == ["Bell Witch: a voice that cursed a Tennessee farm"]  # lines without a name dropped
        assert "Mothman: omen | 900 views" in asked[0] and "format: 3 facts" in asked[0] and "US cryptids" in asked[0]
        assert "then a subscribe" in asked[0] and "3 facts, Story, POV, Theories" in asked[0]  # Shorts end on Subscribe
        analytics.suggest([], "US cryptids")  # other videos: a new key, so Gemini is asked again
        assert len(asked) == 2 and "no data yet" in asked[1]
    finally:
        pipeline.JOBS, pipeline.gemini = orig


def test_analytics_channel_per_key():
    # Each channel's id comes from its own .env name; no key (every call before channels) or an unknown one is Lantern.
    orig = {k: os.environ.get(k) for k in ("YOUTUBE_CHANNEL_ID", "SKITS_CHANNEL_ID")}
    try:
        os.environ.update(YOUTUBE_CHANNEL_ID=" UClantern ", SKITS_CHANNEL_ID="UCskits")
        assert analytics.configured_channel() == analytics.configured_channel("lantern") == "UClantern"
        assert analytics.configured_channel("skits") == "UCskits" and analytics.configured_channel("x") == "UClantern"
        del os.environ["SKITS_CHANNEL_ID"]
        assert analytics.configured_channel("skits") == ""  # not set up yet: no channel, so no feed
    finally:
        for k, v in orig.items():
            os.environ.pop(k, None)
            if v is not None: os.environ[k] = v


def test_suggestions_cached_per_channel():
    # Lantern keeps jobs/.suggestions.json; Roommate Wars gets its own cache, so one never shows the other's ideas.
    orig = (pipeline.JOBS, pipeline.gemini)
    asked = []
    reply = json.dumps({"tips": ["Shorter cold opens."], "topics": ["Fake spider: the shower ambush"]})
    try:
        pipeline.JOBS = Path(tempfile.mkdtemp())
        pipeline.gemini = lambda prompt, json_mode=False: asked.append(prompt) or reply
        lantern = analytics.suggest([], "US cryptids")
        skits = analytics.suggest([], "roommate pranks", "skits")
        assert len(asked) == 2 and "roommate pranks" in asked[1]  # a separate cache: Gemini asked for skits too
        assert analytics.suggest([], "US cryptids") == lantern and analytics.suggest([], "x", key="skits") == skits
        assert len(asked) == 2  # both cached for the day
        assert sorted(f.name for f in pipeline.JOBS.iterdir()) == [".suggestions-skits.json", ".suggestions.json"]
    finally:
        pipeline.JOBS, pipeline.gemini = orig


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
