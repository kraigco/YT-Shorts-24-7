import io, json, os, tempfile, urllib.error
from datetime import date, datetime, timedelta, timezone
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


def test_unlabelled_since_formats_have_no_format():
    # Since the formats (Oct 28 2026), a video with no "Format:" line is an episode, one of its Shorts or a skit: no
    # format, so it never counts in the Lantern Shorts' format scores or pick. One from before is a facts Short.
    feed = FEED.replace("</feed>", """ <entry><yt:videoId>ep1</yt:videoId><title>Survive the Mothman Ep. 1</title>
  <published>2026-10-30T12:00:00+00:00</published>
  <media:group><media:description>You follow the lights.

Voice: x</media:description><media:community><media:starRating count="1" average="5.00" min="1" max="5"/>
   <media:statistics views="99999"/></media:community></media:group></entry>
</feed>""")
    calls, restore = stub_feed(feed)
    try:
        vids = analytics.videos("UCx", now=datetime(2026, 11, 9, tzinfo=timezone.utc))
    finally:
        restore()
    fmt = {v["id"]: v["format"] for v in vids}
    assert fmt["ep1"] is None and fmt["new1"] == "facts" and fmt["old1"] != "facts", fmt
    scores = analytics.format_scores(vids, now=datetime(2026, 11, 9, tzinfo=timezone.utc))
    assert sum(s["count"] for s in scores) == 2  # the episode's 99,999 views count for no format


def test_no_feed_means_no_videos():
    # A channel with no public Short answers 500; no channel id means nothing to fetch.
    calls, restore = stub_feed(urllib.error.HTTPError("u", 500, "Server Error", {}, None))
    orig = os.environ.pop("YOUTUBE_CHANNEL_ID", None)
    try:
        assert analytics.videos("UCx", now=NOW) == [] and analytics.videos(now=NOW) == []
        assert len(calls) == 2 * analytics.TRIES + 1 and calls[-2].endswith("playlist_id=UUSHx")  # then the Shorts one
        assert calls[-1].full_url.endswith("/channel/UCx/shorts")  # last, the channel page, which failed too
        # a feed that worked before and fails now keeps its last numbers instead of going blank
        analytics._feed["UCz"] = (0.0, FEED.encode())
        assert len(analytics.videos("UCz", now=NOW)) == 2
        analytics._feed.clear()
        analytics.urllib.request.urlopen = lambda url, timeout=None: io.BytesIO(b"<not xml")
        assert analytics.videos("UCy", now=NOW) == []
    finally:
        restore()
        if orig is not None: os.environ["YOUTUBE_CHANNEL_ID"] = orig


def test_feed_down_reads_the_pages_instead():
    # Some days the feed answers 404 to every try with Shorts up. Then the channel's /shorts page lists them and each
    # watch page has the numbers, read into the feed's shape: the cache, the views log and the formats work the same.
    pages = {"https://www.youtube.com/channel/UCx/shorts":
                 '"videoId":"abc12345678" "videoId":"abc12345678" "videoId":"gone4567890"',
             "https://www.youtube.com/watch?v=abc12345678":
                 '{"videoDetails":{"videoId":"abc12345678","title":"Mothman: omen","shortDescription":'
                 '"Point Pleasant.\\n\\nFormat: POV","viewCount":"755"},"playerConfig":{}} "likeCount":"24" '
                 '"publishDate":"2026-10-26T18:27:34-07:00"',
             "https://www.youtube.com/watch?v=gone4567890": "a private video: no details on its page"}
    calls, restore = stub_feed(FEED)
    def urlopen(url, timeout=None):
        calls.append(url)
        if isinstance(url, str):  # the feeds
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return io.BytesIO(pages[url.full_url].encode())
    analytics.urllib.request.urlopen = urlopen
    try:
        vids = analytics.videos("UCx", now=NOW)
        n = len(calls)
        assert analytics.videos("UCx", now=NOW) == vids and len(calls) == n  # cached like the feed
        log = analytics.history()
    finally:
        restore()
    assert [v["id"] for v in vids] == ["abc12345678"]  # the private one is skipped, not the channel
    v = vids[0]
    assert v["title"] == "Mothman: omen" and v["views"] == 755 and v["likes"] == 24 and v["format"] == "pov"
    assert v["published"].tzinfo is not None and 1700 < v["per_day"] < 1750  # 755 views in about 10.5 hours
    assert log["abc12345678"][0][1] == 755  # logged for the scorecards, like a feed fetch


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


def test_new_niche_from_numbers_trends_and_shorts_demand():
    # Gemini writes candidate lines from the channel's best Shorts, today's searches and the date; each is scored with
    # the views of the top Shorts on its search (pipeline.blend), so real demand can beat Gemini's own favourite.
    import skit
    orig = (pipeline.gemini, pipeline.trending_searches, pipeline.shorts_views, analytics.videos,
            {k: os.environ.get(k) for k in ("YOUTUBE_CHANNEL_ID", "SKITS_CHANNEL_ID")})
    asked, searched, fetched = [], [], []
    reply = json.dumps([{"niche": "US cryptids", "search": "bigfoot", "score": 70},
                        {"niche": "Harvest  folklore and\nThanksgiving legends", "search": " harvest legend ", "score": 60},
                        {"niche": "x" * 201, "search": "x", "score": 100}, "junk", {"niche": 3}])
    aged = datetime.now(timezone.utc) - timedelta(days=4)
    try:
        os.environ["YOUTUBE_CHANNEL_ID"] = "UCx"
        os.environ.pop("SKITS_CHANNEL_ID", None)
        analytics.videos = lambda channel_id=None, **kw: fetched.append(channel_id) or [
            {"title": "Jersey Devil: the 13th child", "per_day": 40.0, "published": aged},
            {"title": "Mothman: omen", "per_day": 300.0, "published": aged, "format": "pov"}]
        pipeline.trending_searches = lambda: ["Thanksgiving parade"]
        pipeline.shorts_views = lambda names: searched.append(names) or {"bigfoot": 10, "harvest legend": 1e6}
        pipeline.gemini = lambda prompt, json_mode=False: asked.append(prompt) or reply
        line = analytics.new_niche("lantern", "US cryptids", date(2026, 11, 2))
        assert line == "Harvest folklore and Thanksgiving legends"  # 1M views a Short beat Gemini's 70
        assert searched == [["bigfoot", "harvest legend"]]  # the 201-character line was dropped, never measured
        prompt = asked[0]
        assert "Monday, November 02, 2026" in prompt and "Its niche line now: US cryptids" in prompt
        assert prompt.index("Mothman: omen | 300 views a day") < prompt.index("Jersey Devil")  # best first
        assert "format: POV" in prompt and "Thanksgiving parade" in prompt and "US cryptids, urban legends" in prompt
        analytics.new_niche("skits", "", date(2026, 11, 2))
        assert fetched == ["UCx"]  # skits has no channel id yet: no numbers, never Lantern's
        assert skit.DEFAULT_NICHE in asked[1] and "(none yet" in asked[1] and "format:" not in asked[1]
        pipeline.gemini = lambda prompt, json_mode=False: json.dumps([{"niche": " "}])
        try:
            analytics.new_niche("lantern", "US cryptids")
            assert False, "no usable line must raise"
        except ValueError:
            pass
    finally:
        pipeline.gemini, pipeline.trending_searches, pipeline.shorts_views, analytics.videos = orig[:4]
        for k, v in orig[4].items():
            os.environ.pop(k, None)
            if v is not None: os.environ[k] = v


def test_rivals_rank_other_channels_shorts_by_views_a_day():
    # Rising in your niche: this week's Shorts from other channels, read off YouTube's public search and watch pages.
    def watch(vid, views, channel, seconds, published):
        details = json.dumps({"videoId": vid, "title": f"Short {vid} <x>", "lengthSeconds": str(seconds),
                              "channelId": channel, "author": f"Chan {channel}", "viewCount": str(views)})
        return (f'x"videoDetails":{details},"more":1 "publishDate":"{published}" "INNERTUBE_API_KEY":"k{vid[0]}",'
                '"INNERTUBE_CLIENT_VERSION":"2.0" "continuationCommand":{"token":"T' + vid[0] + '",'
                '"request":"CONTINUATION_REQUEST_TYPE_WATCH_NEXT"}')
    pages = {"search cryptid": '"/shorts/aaaaaaaaaaa" "/shorts/bbbbbbbbbbb" "/shorts/ccccccccccc"',
             "search legend": '"/shorts/bbbbbbbbbbb" "/shorts/ddddddddddd" "/shorts/eeeeeeeeeee"',
             "aaaaaaaaaaa": watch("aaaaaaaaaaa", 1000, "UCother", 20, "2026-10-26T12:00:00+00:00"),  # 1 day: 1,000/day
             "bbbbbbbbbbb": watch("bbbbbbbbbbb", 6000, "UCother2", 30, "2026-10-24T12:00:00+00:00"),  # 3 days: 2,000
             "ccccccccccc": watch("ccccccccccc", 9000, "UCmine", 25, "2026-10-26T12:00:00+00:00"),  # ours: left out
             "ddddddddddd": watch("ddddddddddd", 50000, "UCother", 600, "2026-10-26T12:00:00+00:00"),  # 10 min: no Short
             "eeeeeeeeeee": "a private video, no details"}
    asked = []

    def fetch(url, body=None):
        asked.append(url)
        if "youtubei/v1/next?key=kb" in url and body["continuation"] == "Tb":  # its comments come with their header
            return ('{"commentsHeaderRenderer":{}, "mutations":[{"payload":{"commentEntityPayload":{"key":"k",'  # YouTube's shape
                    '"properties":{"commentId":"c1","content":{"content":"Do the \\"Bell Witch\\" next"}}}}}]}')
        if "youtubei" in url:
            return "{}"  # no comments
        if "results?" in url:
            return pages["search " + ("cryptid" if "cryptid" in url else "legend")]
        return pages[url[-11:]]
    got = analytics.find_rivals(["cryptid", "legend"], {"UCmine"}, fetch=fetch, now=NOW)
    assert [(r["id"], round(r["per_day"]), r["channel"]) for r in got] == [
        ("bbbbbbbbbbb", 2000, "Chan UCother2"), ("aaaaaaaaaaa", 1000, "Chan UCother")]
    assert got[0]["comments"] == ['Do the "Bell Witch" next'] and got[1]["comments"] == []
    assert got[0]["url"] == "https://youtube.com/shorts/bbbbbbbbbbb" and got[0]["views"] == 6000
    assert got[0]["title"] == "Short bbbbbbbbbbb <x>"
    assert sum("watch?v=bbbbbbbbbbb" in u for u in asked) == 1  # found by both searches, read once
    assert all("sp=EgIIAw%3D%3D" in u for u in asked if "results?" in u)  # uploaded this week
    assert analytics.find_rivals(["x"], set(), fetch=lambda url: (_ for _ in ()).throw(OSError())) == []


def test_rivals_cached_for_the_home_page():
    d, orig = Path(tempfile.mkdtemp()), (pipeline.JOBS, analytics.find_rivals)
    pipeline.JOBS, calls = d, []
    analytics.find_rivals = lambda queries, own, **kw: calls.append(queries) or [{"id": "a", "per_day": 5.0}]
    try:
        assert analytics.rivals("skits", wait=True) == [{"id": "a", "per_day": 5.0}]  # fetched, then cached on disk
        assert analytics.rivals("skits", wait=True) == [{"id": "a", "per_day": 5.0}] and len(calls) == 1
        assert calls[0] == analytics.RIVAL_QUERIES["skits"] and (d / ".rivals-skits.json").exists()
        assert analytics.rivals("lantern") == []  # nothing cached yet: home shows nothing and fetches behind
        assert analytics.rival_comments("skits") == []  # comments come only from the cache, never fetched here
        (d / ".rivals-skits.json").write_text(json.dumps({"at": 0, "shorts": [
            {"id": "a", "comments": ["Do the fake spider one", "lol"]}, {"id": "b"}, {"id": "c", "comments": ["x"]}]}))
        assert analytics.rival_comments("skits") == ["Do the fake spider one", "lol", "x"]
    finally:
        pipeline.JOBS, analytics.find_rivals = orig


def test_subscribers_from_the_channel_page():
    # YouTube shows the count rounded on the channel page, in the header's metadata row
    pages, asked = ['{"metadataParts":[{"text":{"content":"1.2K subscribers"}}]}', "<a changed page>"], []
    orig = analytics._page
    analytics._page = lambda url: asked.append(url) or pages.pop(0)
    analytics._subs.clear()
    try:
        assert analytics.subscribers("UCx", wait=True) == "1.2K" and asked == ["https://www.youtube.com/channel/UCx"]
        assert analytics.subscribers("UCx") == "1.2K" and len(asked) == 1  # cached for 30 minutes
        analytics._subs["UCx"] = (0.0, "1.2K")  # stale, and the page changed: the last count stays
        assert analytics.subscribers("UCx", wait=True) == "1.2K" and len(asked) == 2
        analytics._page = lambda url: '"content":"1 subscriber"'
        assert analytics.subscribers("UCy", wait=True) == "1"
    finally:
        analytics._page = orig


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
