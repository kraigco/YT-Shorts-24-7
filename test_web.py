import contextlib, hashlib, http.client, io, json, os, pathlib, re, shutil, tempfile, threading, time, urllib.parse
from contextlib import contextmanager
from pathlib import Path

import clips, pipeline, runner, web
from pipeline import get_status, new_job, set_status


@contextmanager
def dashboard():
    """Real server on an ephemeral port; JOBS and topics in a temp dir; runner.start only records calls."""
    import series
    d = Path(tempfile.mkdtemp())
    orig = (pipeline.JOBS, runner.TOPICS, runner.NICHE, runner.start, os.environ.get("KIT_DIR"), series.seasons_dir)
    pipeline.JOBS, runner.TOPICS, runner.NICHE = d, d / "topics.txt", d / "niche.txt"
    series.seasons_dir = lambda key: d / ".seasons" / key  # never the repo's own seasons
    os.environ["KIT_DIR"] = str(d / "kits")  # phone copies stay here, never in the real OneDrive
    started = []
    runner.start = lambda fn, *args: started.append((fn, *args))
    server = web.make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]

    def call(method, path, form=None, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        headers = {"Host": f"127.0.0.1:{port}", **{k.replace("_", "-"): v for k, v in headers.items()}}
        body = None
        if form is not None:
            body = urllib.parse.urlencode(form)
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        conn.request(method, path, body, headers)
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp, data

    try:
        yield call, started, port
    finally:
        server.shutdown()
        server.server_close()
        pipeline.JOBS, runner.TOPICS, runner.NICHE, runner.start = orig[:4]
        os.environ.pop("KIT_DIR") if orig[4] is None else os.environ.__setitem__("KIT_DIR", orig[4])
        series.seasons_dir = orig[5]


def version(page: bytes, form: str = "topics") -> str:
    """The fingerprint the home page's topics (or series) forms will post back."""
    return re.search(rf'action="/{form}/\w+"><input type="hidden" name="version" value="(\w*)"', page.decode())[1]


GOOD = {"title": "T", "hashtags": ["a"],
        "scenes": [{"narration": f"<b>n{i}</b>", "image_prompt": f"p{i}"} for i in range(6)]}


def test_escapes_untrusted_text():
    with dashboard() as (call, started, port):
        job = new_job("<img src=x onerror=alert(3)>")
        (job / "script.txt").write_text("<script>alert(1)</script>", encoding="utf-8")
        runner.note(job, "<i>quota</i>")
        runner.TOPICS.write_text("</textarea><script>alert(2)</script>\n", encoding="utf-8")
        for path in ("/", f"/job/{job.name}"):
            resp, body = call("GET", path)
            text = body.decode()
            assert resp.status == 200 and "<script>alert" not in text and "<img src=x" not in text, path
            assert "&lt;i&gt;quota&lt;/i&gt;" in text and "<i>quota" not in text, path
        assert "&lt;script&gt;alert(1)" in call("GET", f"/job/{job.name}")[1].decode()
        assert "&lt;/textarea&gt;" in call("GET", "/")[1].decode()


def test_cross_site_post_blocked():
    with dashboard() as (call, started, port):
        resp, _ = call("POST", "/new", {"topic": "Evil"}, Origin="http://evil.example")
        assert resp.status == 403 and runner.jobs() == [] and started == []
        resp, _ = call("POST", "/new", {"topic": "Good one"}, Origin=f"http://127.0.0.1:{port}")
        [job] = runner.jobs()
        assert resp.status == 303 and resp.getheader("Location") == f"/job/{job.name}"
        assert started == [(runner.advance, job)]
        resp, _ = call("POST", "/new", {"topic": "No origin"})  # forms without Origin still work
        assert resp.status == 303 and len(runner.jobs()) == 2


def test_bad_host_blocked():
    with dashboard() as (call, started, port):
        job = new_job("x")
        for host in ("evil.example", f"evil.example:{port}", f"127.0.0.1:{port + 1}"):
            assert call("GET", "/", Host=host)[0].status == 403
            assert call("GET", f"/job/{job.name}", Host=host)[0].status == 403
            assert call("POST", "/new", {"topic": "y"}, Host=host)[0].status == 403
        assert len(runner.jobs()) == 1
        assert call("GET", "/", Host=f"localhost:{port}")[0].status == 200


def test_path_traversal_404():
    with dashboard() as (call, started, port):
        job = new_job("x")
        (pipeline.JOBS / "pipeline.py").write_text("secret")  # sibling of the job folder
        (pipeline.JOBS / "nostatus").mkdir()
        (pipeline.JOBS / "nostatus" / "a.txt").write_text("a")
        (pipeline.JOBS / "Bad_Name").mkdir()
        (pipeline.JOBS / "Bad_Name" / "status").write_text("drafted")
        for path in ("/job/Bad_Name", "/files/Bad_Name/status",f"/files/{job.name}/../pipeline.py", f"/files/{job.name}/%2e%2e/pipeline.py",
                     f"/files/{job.name}/%2e%2e/%2e%2e/pipeline.py", f"/files/{job.name}/..%5cpipeline.py",
                     f"/files/{job.name}/missing.png", f"/files/{job.name}/", "/files/nostatus/a.txt",
                     "/job/../x", "/job/nostatus", "/job/UPPER", "/nope"):
            resp, body = call("GET", path)
            assert resp.status == 404 and b"secret" not in body and b"drafted" not in body, path
        assert call("GET", f"/files/{job.name}/topic.txt")[1] == b"x"


def test_video_range():
    with dashboard() as (call, started, port):
        job = new_job("x")
        data = bytes(i % 251 for i in range(1000))
        (job / "video.mp4").write_bytes(data)
        resp, body = call("GET", f"/files/{job.name}/video.mp4", Range="bytes=10-19")
        assert resp.status == 206 and body == data[10:20]
        assert resp.getheader("Content-Range") == "bytes 10-19/1000"
        assert resp.getheader("Accept-Ranges") == "bytes"
        resp, body = call("GET", f"/files/{job.name}/video.mp4", Range="bytes=990-")
        assert resp.status == 206 and body == data[990:] and resp.getheader("Content-Range") == "bytes 990-999/1000"
        resp, body = call("GET", f"/files/{job.name}/video.mp4")
        assert resp.status == 200 and body == data and resp.getheader("Content-Type") == "video/mp4"
        assert call("GET", f"/files/{job.name}/video.mp4", Range="bytes=2000-")[0].status == 416


def test_stale_action_ignored():
    with dashboard() as (call, started, port):
        job = new_job("x")
        set_status(job, "rendered")
        resp, _ = call("POST", f"/job/{job.name}/approve_script", {"script": "new"})
        assert resp.status == 303 and resp.getheader("Location") == f"/job/{job.name}"
        assert get_status(job) == "rendered" and not (job / "script.txt").exists() and started == []
        resp, _ = call("POST", f"/job/{job.name}/bogus", {})
        assert resp.status == 303 and get_status(job) == "rendered"


def test_approve_script_saves_edit():
    with dashboard() as (call, started, port):
        job = new_job("x")
        (job / "script.txt").write_text("old", encoding="utf-8")
        assert 'name="script"' in call("GET", f"/job/{job.name}")[1].decode()
        call("POST", f"/job/{job.name}/save_script", {"script": "draft\r\ntwo"})
        assert (job / "script.txt").read_text() == "draft\ntwo" and get_status(job) == "drafted"  # no \r\r\n
        call("POST", f"/job/{job.name}/approve_script", {"script": "  "})  # blank must not wipe the script
        assert (job / "script.txt").read_text() == "draft\ntwo" and get_status(job) == "drafted"
        resp, _ = call("POST", f"/job/{job.name}/approve_script", {"script": "Once, a keeper said “no”."})
        assert resp.status == 303 and get_status(job) == "script_ok"
        assert (job / "script.txt").read_text(encoding="utf-8") == "Once, a keeper said “no”."
        assert started == [(runner.advance, job)]


def test_scene_grid_and_regen():
    with dashboard() as (call, started, port):
        job = new_job("x")
        set_status(job, "script_ok")
        (job / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
        (job / "scenes").mkdir()
        for n in range(1, 7):
            (job / "scenes" / f"{n:02d}.png").write_bytes(b"png")
        text = call("GET", f"/job/{job.name}")[1].decode()
        assert f'src="/files/{job.name}/scenes/02.png?v=' in text and "&lt;b&gt;n1&lt;/b&gt;" in text
        assert ">p1</textarea>" in text and "approve_images" in text
        call("POST", f"/job/{job.name}/regen", {"n": "2", "prompt": "a lighthouse"})
        call("POST", f"/job/{job.name}/regen", {"n": "99", "prompt": "out of range"})
        assert started == [(runner.regen_scene, job, 2, "a lighthouse")]
        call("POST", f"/job/{job.name}/approve_images", {})
        assert get_status(job) == "images_ok" and started[-1] == (runner.advance, job)


def test_retry_only_when_stalled():
    with dashboard() as (call, started, port):
        job = new_job("x")  # drafted with no script yet: stalled
        page = call("GET", f"/job/{job.name}")[1].decode()
        assert "/retry" in page and "Retry runs this step again" in page  # the way out, not just the error
        call("POST", f"/job/{job.name}/retry", {})
        assert started == [(runner.advance, job)]
        (job / "script.txt").write_text("s")  # waiting for a human now, not stalled
        call("POST", f"/job/{job.name}/retry", {})
        assert len(started) == 1


def test_posted_reject_and_topics():
    with dashboard() as (call, started, port):
        job = new_job("x")
        set_status(job, "rendered")
        (job / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
        (job / "video.mp4").write_bytes(b"v")
        text = call("GET", f"/job/{job.name}")[1].decode()
        assert f'src="/files/{job.name}/video.mp4"' in text and pipeline.CREDIT in text and "Altered content" in text
        call("POST", f"/job/{job.name}/posted", {})
        assert get_status(job) == "done"
        call("POST", f"/job/{job.name}/reject", {})  # not allowed once done
        assert get_status(job) == "done"
        other = new_job("y")
        call("POST", f"/job/{other.name}/reject", {})
        assert get_status(other) == "rejected"


def test_home_never_refreshes():
    # Home has input boxes; an auto-refresh while a job renders would wipe half-typed topics.
    with dashboard() as (call, started, port):
        job = new_job("busy one")
        runner.BUSY.add(job.name)
        try:
            body = call("GET", "/")[1].decode()
        finally:
            runner.BUSY.discard(job.name)
        assert 'http-equiv="refresh"' not in body and "working" in body


def test_images_show_while_drawing():
    # While the images are drawn, each one shows as soon as it exists, read-only, with the rest marked not drawn yet.
    with dashboard() as (call, started, port):
        job = new_job("drawing")
        set_status(job, "script_ok")
        (job / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
        (job / "scenes").mkdir()
        (job / "scenes" / "01.png").write_bytes(b"png")
        runner.BUSY.add(job.name)
        try:
            body = call("GET", f"/job/{job.name}")[1].decode()
        finally:
            runner.BUSY.discard(job.name)
        assert f"/files/{job.name}/scenes/01.png" in body and "Not drawn yet." in body and "Redo image" not in body


def test_progress_and_spinner():
    # Each unfinished video shows its rough %, and a spinner only while it is working (not while it waits its turn).
    with dashboard() as (call, started, port):
        job = new_job("half drawn")
        set_status(job, "script_ok")
        (job / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
        (job / "scenes").mkdir()
        for n in range(1, 4):
            (job / "scenes" / f"{n:02d}.png").write_bytes(b"png")
        assert web.progress(job) == 15 + 45 * 3 // len(GOOD["scenes"])
        runner.BUSY.add(job.name)
        try:
            runner.log(job, "Image 3/6 done")
            page = call("GET", f"/job/{job.name}")[1].decode()
            home = call("GET", "/")[1].decode()
            runner.log(job, "Waiting for another video's images to finish…")
            waiting = call("GET", f"/job/{job.name}")[1].decode()
        finally:
            runner.BUSY.discard(job.name)
        pct = f"{web.progress(job)}%"
        assert 'class="spin"' in page and pct in page and '<progress class="bar"' in page and pct in home
        assert 'class="spin"' not in waiting and pct in waiting
        set_status(job, "rendered")
        assert web.progress(job) == 100 and "%</span>" not in web.doing(job)


def test_analytics_page():
    # The channel's numbers, best views a day first, and Gemini's next topics, which one button adds to Up next.
    from datetime import datetime, timezone
    vids = [{"id": "a", "title": "Old <hit>", "url": "https://youtube.com/shorts/a", "views": 9000, "likes": 300,
             "per_day": 900.0, "published": datetime(2026, 10, 1, tzinfo=timezone.utc), "format": "pov"},
            {"id": "b", "title": "New one", "url": "https://youtube.com/shorts/b", "views": 500, "likes": 20,
             "per_day": 1000.0, "published": datetime(2026, 10, 26, tzinfo=timezone.utc), "format": "story"}]
    ideas = {"tips": ["Name the creature first"], "topics": ["Bigfoot: tracks in the snow", "Wendigo: hunger"]}
    hour, a0, b0 = 3600, vids[0]["published"].timestamp(), vids[1]["published"].timestamp()
    log = {"a": [(a0 + 24 * hour, 1000), (a0 + 7 * 24 * hour, 5000)], "b": [(b0 + 24 * hour, 400)]}
    # theories has the top median but only 2 scored Shorts, so it is still testing; pov is best of those past 3
    scores = [{"format": "facts", "label": "3 facts", "count": 1, "median": None},
              {"format": "story", "label": "Story", "count": 4, "median": 300.0},
              {"format": "pov", "label": "POV", "count": 3, "median": 500.0},
              {"format": "theories", "label": "Theories", "count": 2, "median": 1000.0}]
    orig = (web.analytics.videos, web.analytics.suggest, web.analytics.configured_channel, web.analytics.history,
            getattr(web.analytics, "format_scores", None))
    web.analytics.videos, web.analytics.suggest = lambda **kw: vids, lambda v, niche: ideas
    web.analytics.history, web.analytics.format_scores = lambda: log, lambda v: scores
    try:
        with dashboard() as (call, started, port):
            runner.TOPICS.write_text("Bigfoot: already queued\n", encoding="utf-8")
            assert 'class="strip"' not in call("GET", "/")[1].decode()  # no channel set: no strip
            web.analytics.configured_channel = lambda key="lantern": "UCx"
            home = call("GET", "/")[1].decode()
            strip = home.split('class="strip"')[1].split("</section>")[0]  # home's top strip, from the cache
            assert "9,500" in strip and strip.index("New one") < strip.index("Old &lt;hit&gt;") and ">1.1x<" in strip
            assert 'href="/analytics"' in strip and ">Analytics<" not in home  # the full page: the strip's heading
            page = call("GET", "/analytics")[1].decode()
            assert "9,500" in page and "Name the creature first" in page
            assert page.index("New one") < page.index("Old &lt;hit&gt;")  # best views a day first, escaped
            assert ">1.1x</span>" in page and "41.7 VPH" in page and "outlier" not in page  # vs the median, 950
            assert "3.0x outlier" in web.outlier(3.0) and "hot" in web.outlier(2.0)
            # each Short's scorecard: its views by age against the other Short's, from the views log
            new, old = page.split('<details class="sc">')[1:]
            assert '<polyline class="me"' in old and '<polyline class="typ"' in old and "3.3%" in old  # 300/9000
            assert "<td>1,000</td><td>400</td>" in old and "<td>5,000</td><td>—</td>" in old  # b never logged 7 days
            assert "<td>400</td><td>1,000</td>" in new
            # each Short's format chip by its title, and the Formats panel before the list of Shorts
            assert 'New one</a><span class="fmt">Story</span>' in page
            assert 'Old &lt;hit&gt;</a><span class="fmt">POV</span>' in page
            panel = page.split('<ul class="formats">')[1].split("</ul>")[0]
            assert page.index('class="formats"') < page.index("Each Short, by views a day")
            facts, story, pov, theories = panel.split("</li>")[:4]
            assert "3 facts" in facts and "<b>—</b> a day · 1 scored" in facts and ">testing<" in facts
            assert "<b>300</b> a day · 4 scored" in story and "testing" not in story and "best" not in story
            assert ">best<" in pov and "width:50%" in pov and "best" not in theories
            assert ">testing<" in theories and "width:100%" in theories and "<i " not in facts
            web.analytics.format_scores = lambda v: [dict(s, count=1, median=None) for s in scores]
            assert "best</span>" not in call("GET", "/analytics")[1].decode()  # all testing: no best yet
            web.analytics.history = lambda: {}
            assert "once this dashboard has logged" in call("GET", "/analytics")[1].decode()
            resp, _ = call("POST", "/analytics/topics", {"topic0": ideas["topics"][0], "topic1": ideas["topics"][1]})
            assert resp.status == 303
            assert runner.TOPICS.read_text(encoding="utf-8") == "Bigfoot: already queued\nWendigo: hunger\n"
            web.analytics.videos = lambda **kw: []
            assert "No public Shorts yet" in call("GET", "/analytics")[1].decode()
            assert "once one is public" in call("GET", "/")[1].decode()
    finally:
        (web.analytics.videos, web.analytics.suggest, web.analytics.configured_channel, web.analytics.history,
         web.analytics.format_scores) = orig


def test_second_server_cannot_share_port():
    a = web.make_server(0)
    try:
        web.make_server(a.server_address[1])
        assert False, "two dashboards would both run the scheduler"
    except OSError:
        pass
    finally:
        a.server_close()


def test_actions_ignored_while_busy():
    # approve_images while a regen runs would set images_ok but advance couldn't claim the job: stuck, no render.
    with dashboard() as (call, started, port):
        job = new_job("x")
        set_status(job, "script_ok")
        (job / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
        runner.BUSY.add(job.name)
        try:
            resp, _ = call("POST", f"/job/{job.name}/approve_images", {})
            assert resp.status == 303 and get_status(job) == "script_ok"
            call("POST", f"/job/{job.name}/regen", {"n": "2", "prompt": "lost edit"})
            assert started == []
            call("POST", f"/job/{job.name}/reject", {})  # reject must still work mid-step, and stop it
            assert get_status(job) == "rejected" and runner.cancelled(job)
        finally:
            runner._release(job)


def test_cancel_while_busy():
    with dashboard() as (call, started, port):
        job = new_job("x")
        runner.BUSY.add(job.name)
        try:
            page = call("GET", f"/job/{job.name}")[1].decode()
            assert f"/job/{job.name}/cancel" in page and "/reject" not in page
            call("POST", f"/job/{job.name}/cancel", {})
            assert runner.cancelled(job)
            page = call("GET", f"/job/{job.name}")[1].decode()
            assert "Stopping" in page and "/cancel" not in page and 'http-equiv="refresh"' in page
        finally:
            runner._release(job)
        call("POST", f"/job/{job.name}/cancel", {})  # idle: nothing to cancel
        assert not runner.cancelled(job)
        assert "/cancel" not in call("GET", f"/job/{job.name}")[1].decode()
        runner.note(job, runner.CANCELLED_NOTE)
        call("POST", f"/job/{job.name}/reject", {})  # its "press Retry" note must not outlive the job
        assert get_status(job) == "rejected" and runner.read_note(job) == ""
        assert "Press Retry" not in call("GET", "/")[1].decode()


def test_unc_path_never_resolved():
    # Resolving \\host\share makes Windows open an SMB connection (leaks the NTLM hash) even if we then 404.
    with dashboard() as (call, started, port):
        job = new_job("x")
        (job / "scenes").mkdir()
        (job / "scenes" / "01.png").write_bytes(b"png")
        (job / "video.mp4").write_bytes(b"v")
        seen, resolve = [], pathlib.Path.resolve
        def spy(self, *args, **kwargs):
            seen.append(str(self))
            return self if "evil.example" in str(self) else resolve(self, *args, **kwargs)  # no real SMB in tests
        pathlib.Path.resolve = spy
        try:
            for rel in ("%2F%2Fevil.example%2Fshare%2Fx.png", "%5C%5Cevil.example%5Cshare%5Cx.png"):
                assert call("GET", f"/files/{job.name}/{rel}")[0].status == 404, rel
            assert call("GET", f"/files/{job.name}/scenes/01.png")[1] == b"png"
            assert call("GET", f"/files/{job.name}/video.mp4")[1] == b"v"
        finally:
            pathlib.Path.resolve = resolve
        assert seen and not [s for s in seen if "evil.example" in s], seen


def test_remove_topic():
    # Each queued topic has its own trash button; there is no list to edit. A stale page removes nothing, so a topic
    # the daily run took meanwhile can't shift the button onto the wrong one.
    with dashboard() as (call, started, port):
        runner.TOPICS.write_text("A: one [70% viral]\n\nB\nC\n", encoding="utf-8")
        page = call("GET", "/")[1]
        assert page.decode().count('action="/topics/remove"') == 3 and 'name="topics"' not in page.decode()
        assert 'aria-label="Remove A"' in page.decode()
        resp, _ = call("POST", "/topics/remove", {"version": version(page), "n": "1"})
        assert resp.status == 303 and runner.TOPICS.read_text(encoding="utf-8") == "A: one [70% viral]\nC\n"
        resp, _ = call("POST", "/topics/remove", {"version": version(page), "n": "0"})  # stale page
        assert runner.TOPICS.read_text(encoding="utf-8") == "A: one [70% viral]\nC\n"
        page = call("GET", "/")[1]
        for n in ("2", "x", "-1"):  # past the end or not a number: nothing happens
            call("POST", "/topics/remove", {"version": version(page), "n": n})
        assert runner.TOPICS.read_text(encoding="utf-8") == "A: one [70% viral]\nC\n"


def test_corrupt_scenes_still_rejectable():
    with dashboard() as (call, started, port):
        bad = new_job("x")
        set_status(bad, "script_ok")
        (bad / "scenes.json").write_text("{bad", encoding="utf-8")
        resp, body = call("GET", f"/job/{bad.name}")
        text = body.decode()
        assert resp.status == 200 and "Expecting property name" in text, text
        assert f"/job/{bad.name}/reject" in text and f"/job/{bad.name}/retry" in text
        job = new_job("y")
        set_status(job, "rendered")
        (job / "scenes.json").write_text(json.dumps({"title": "T", "scenes": []}), encoding="utf-8")  # no hashtags
        resp, body = call("GET", f"/job/{job.name}")
        assert resp.status == 200 and "hashtags" in body.decode() and f"/job/{job.name}/reject" in body.decode()
        call("POST", f"/job/{job.name}/reject", {})
        assert get_status(job) == "rejected"


def test_second_launch_opens_running_dashboard():
    # run_web.vbs autostarts; running it again to open the dashboard must open the browser, not crash.
    first, env, opened = web.make_server(0), dict(os.environ), []
    url = f"http://127.0.0.1:{first.server_address[1]}/"
    try:
        os.environ.update(DASHBOARD_PORT=str(first.server_address[1]), DAILY_TIME="9:00")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            web.main(browser=opened.append)  # returns instead of serving
        assert opened == [url] and f"already running at {url}" in out.getvalue()
        os.environ["DAILY_TIME"] = "9am"
        try:
            web.main(browser=opened.append)
            assert False, "a bad DAILY_TIME must stop startup"
        except SystemExit as e:
            assert "DAILY_TIME" in str(e.code) and len(opened) == 1
    finally:
        first.server_close()
        os.environ.clear()
        os.environ.update(env)


def test_progress_log_shown():
    with dashboard() as (call, started, port):
        job = new_job("busy")
        runner.log(job, "Image 3/8 done <b>")
        runner.BUSY.add(job.name)
        try:
            page = call("GET", f"/job/{job.name}")[1].decode()
            home = call("GET", "/")[1].decode()
        finally:
            runner.BUSY.discard(job.name)
        assert "Image 3/8 done &lt;b&gt;" in page and "<b>" not in page.split("Image 3/8")[1][:20]
        assert "Image 3/8 done" in home


@contextmanager
def inbox():
    orig, clips.INBOX = clips.INBOX, Path(tempfile.mkdtemp()) / "inbox"
    try:
        yield clips.INBOX
    finally:
        clips.INBOX = orig


def test_new_clips_from_inbox():
    with dashboard() as (call, started, port), inbox() as box:
        text = call("GET", "/")[1].decode()
        assert "New clips" in text and str(box) in text and 'action="/clips"' not in text  # empty inbox: no form
        (box / "a&b talk.mp4").write_bytes(b"v")
        text = call("GET", "/")[1].decode()
        assert 'action="/clips"' in text and 'value="a&amp;b talk.mp4"' in text and "a&b" not in text
        for form in ({"source": "../secret.mp4", "layout": "fit"}, {"source": "a&b talk.mp4", "layout": "zoom"},
                     {"source": "a&b talk.mp4"}):
            resp, _ = call("POST", "/clips", form)
            assert resp.status == 303 and resp.getheader("Location") == "/"
        assert runner.jobs() == [] and started == []
        move = clips.shutil.move
        def locked(*a):
            raise PermissionError(32, "The process cannot access the file because it is being used by another process")
        clips.shutil.move = locked
        try:
            resp, body = call("POST", "/clips", {"source": "a&b talk.mp4", "layout": "fill"})
        finally:
            clips.shutil.move = move
        assert resp.status == 409 and "being used by another process" in body.decode() and "try again" in body.decode()
        assert runner.jobs() == [] and started == [] and (box / "a&b talk.mp4").exists()
        resp, _ = call("POST", "/clips", {"source": "a&b talk.mp4", "layout": "fill", "rules": "r", "extra": "#ad"})
        [job] = runner.jobs()
        assert resp.status == 303 and resp.getheader("Location") == f"/job/{job.name}"
        assert started == [(runner.advance, job)] and get_status(job) == "clipping"
        assert (job / "source.mp4").exists() and (job / "extra.txt").read_text() == "#ad"
        page = call("GET", f"/job/{job.name}")[1].decode()
        assert "Transcribe" in page and f"/job/{job.name}/retry" in page and f"/job/{job.name}/reject" in page
        assert "Transcribe" in call("GET", "/")[1].decode()


def test_clip_review():
    with dashboard() as (call, started, port):
        job = new_job("talk", status="clips_ready")
        (job / "layout.txt").write_text("fit")  # no source.mp4: the clip pages must not need it
        (job / "extra.txt").write_text("#ad @me")
        (job / "moments.json").write_text(json.dumps({"clips": [
            {"start": 12.0, "end": 40.0, "hook": "<i>Hook</i>", "hashtags": ["fun"], "dropped": False, "viral": 82},
            {"start": 75.5, "end": 100.0, "hook": "Two", "hashtags": [], "dropped": False}]}))
        for c in clips.moments(job):
            clips.clip_path(job, c).parent.mkdir(exist_ok=True)
            clips.clip_path(job, c).write_bytes(b"v")
        text = call("GET", f"/job/{job.name}")[1].decode()
        assert f'src="/files/{job.name}/clips/12000-40000.mp4?v=' in text and "&lt;i&gt;Hook" in text
        assert "<i>Hook" not in text and 'readonly value="&lt;i&gt;Hook&lt;/i&gt;"' in text and "#fun" in text and "#ad @me" in text and "0:12" in text and "1:15" in text
        assert "Paid promotion" in text and "Your turn" in text and "<span>Cut</span>" in text
        assert ">82% viral<" in text and text.count("% viral<") == 1  # clips from before scoring show none
        for action in ("drop", "repick", "posted", "reject"):
            assert f"/job/{job.name}/{action}" in text, action
        assert call("GET", f"/files/{job.name}/clips/75500-100000.mp4")[1] == b"v"
        call("POST", f"/job/{job.name}/drop", {"n": "2"})
        call("POST", f"/job/{job.name}/drop", {"n": "9"})
        call("POST", f"/job/{job.name}/drop", {"n": "x"})
        assert [c["dropped"] for c in clips.moments(job)] == [False, True]
        text = call("GET", f"/job/{job.name}")[1].decode()
        assert "Restore" in text and "75500-100000.mp4" not in text
        call("POST", f"/job/{job.name}/posted", {})
        assert get_status(job) == "done"
        text = call("GET", f"/job/{job.name}")[1].decode()
        assert "12000-40000.mp4" in text and "75500-100000.mp4" not in text and f"/job/{job.name}/drop" not in text
        call("POST", f"/job/{job.name}/repick", {})  # too late once posted
        assert get_status(job) == "done" and (job / "moments.json").exists() and started == []


def test_clip_repick():
    with dashboard() as (call, started, port):
        job = new_job("talk", status="clips_ready")
        (job / "source.mp4").write_bytes(b"v")
        (job / "moments.json").write_text(json.dumps({"clips": [
            {"start": 12.0, "end": 40.0, "hook": "Hook", "hashtags": [], "dropped": False}]}))
        runner.BUSY.add(job.name)
        try:
            call("POST", f"/job/{job.name}/repick", {})  # never while a step runs
            assert get_status(job) == "clips_ready" and started == []
        finally:
            runner._release(job)
        call("POST", f"/job/{job.name}/repick", {})
        assert get_status(job) == "clipping" and not (job / "moments.json").exists()
        assert started == [(runner.advance, job)]


def test_title_and_caption():
    with dashboard() as (call, started, port):
        job = new_job("x")
        set_status(job, "rendered")
        (job / "scenes.json").write_text(json.dumps({**GOOD, "title": '<b>"T"</b>', "caption": "Cap line"}))
        text = call("GET", f"/job/{job.name}")[1].decode()
        assert 'id="title" type="text" name="title" required maxlength="100" value="&lt;b&gt;&quot;T&quot;&lt;/b&gt; #shorts #viralshorts #a"' in text
        assert ">Cap line\n\n#a\n\n" in text and "<b>" not in text.split('id="title"')[1][:80]
        assert "10 characters" in text and "No name, number or date" in text  # the title checks


def test_suggest_topics():
    with dashboard() as (call, started, port):
        new_job("Old story")
        calls, orig = [], web.p.suggest_topics
        web.p.suggest_topics = lambda avoid, n=5, theme="", niche="", asked=(): (calls.append(avoid), ["New one", "Two"])[1]
        try:
            runner.TOPICS.write_text("A\n", encoding="utf-8")
            page = call("GET", "/")[1]
            assert 'formaction="/topics/suggest"' in page.decode()
            resp, _ = call("POST", "/topics/suggest", {"version": version(page)})
            # Gemini takes seconds: the request answers at once
            assert resp.status == 303 and runner.TOPICS.read_text(encoding="utf-8") == "A\n"
            runner.TOPICS.write_text("A\nTyped", encoding="utf-8")
            assert started == [(runner._suggest, "")] and runner.SUGGESTING.is_set()
            page = call("GET", "/")[1]  # while it works, the page says so, updates itself, and blocks a second click
            text = page.decode()
            assert "Asking Gemini" in text and 'http-equiv="refresh"' in text and 'suggest" disabled' in text
            call("POST", "/topics/suggest", {"version": version(page)})  # a double click
            assert len(started) == 1
            runner._suggest()
            assert runner.TOPICS.read_text(encoding="utf-8") == "A\nTyped\nNew one\nTwo\n"
            assert calls == [["A", "Typed", "Old story"]] and not runner.SUGGESTING.is_set()
            assert 'http-equiv="refresh"' not in call("GET", "/")[1].decode()
            # A story already in the file is never appended twice, whatever Gemini returns.
            web.p.suggest_topics = lambda avoid, n=5, theme="", niche="", asked=(): ["two: again", "Fresh: y [70% viral]"]
            runner._suggest()
            assert runner.TOPICS.read_text(encoding="utf-8") == "A\nTyped\nNew one\nTwo\nFresh: y [70% viral]\n"
            def down(avoid, n=5, theme="", niche="", asked=()):
                raise pipeline.QuotaError("Gemini free-tier quota hit")
            web.p.suggest_topics = down
            runner._suggest()
            assert "quota hit" in call("GET", "/")[1].decode()  # the failure is shown once
            assert "quota hit" not in call("GET", "/")[1].decode() and not runner.SUGGESTING.is_set()
            resp, _ = call("POST", "/topics/suggest", {"version": "stale"})
            assert resp.status == 409 and "Fresh: y" in runner.TOPICS.read_text(encoding="utf-8") and len(started) == 1
        finally:
            web.p.suggest_topics = orig
            runner.SUGGESTING.clear()


@contextmanager
def env(**values):
    """Set (or, with None, remove) environment variables for the block."""
    old = {k: os.environ.get(k) for k in values}
    try:
        for k, v in values.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        yield
    finally:
        for k, v in old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def test_password_login():
    public = "my-pc.tail1234.ts.net"
    delay, web.LOGIN_DELAY = web.LOGIN_DELAY, 0
    try:
        with env(DASHBOARD_PASSWORD="correct horse battery", PUBLIC_HOST=f"https://{public}/"), \
                dashboard() as (call, started, port):
            job = new_job("x")
            for path in ("/", f"/job/{job.name}", f"/files/{job.name}/topic.txt", "/nope"):
                resp, _ = call("GET", path)  # nothing but the sign-in page without a session
                assert resp.status == 303 and resp.getheader("Location") == "/login", path
            resp, _ = call("POST", "/new", {"topic": "sneaky"})
            assert resp.status == 303 and resp.getheader("Location") == "/login" and runner.jobs() == [job]
            assert 'type="password"' in call("GET", "/login")[1].decode()
            resp, body = call("POST", "/login", {"password": "wrong"})
            assert resp.status == 401 and "Wrong password" in body.decode() and not resp.getheader("Set-Cookie")
            resp, _ = call("POST", "/login", {"password": "correct horse battery"}, Host=public,
                           Origin=f"https://{public}")
            cookie = resp.getheader("Set-Cookie")
            assert resp.status == 303 and resp.getheader("Location") == "/"
            assert all(a in cookie for a in ("HttpOnly", "Secure", "SameSite=Lax", "Max-Age=2592000")), cookie
            sid = cookie.split(";")[0]
            resp, body = call("GET", "/", Cookie=sid, Host=public)
            assert resp.status == 200 and "Log out" in body.decode() and resp.getheader("Cache-Control") == "no-store"
            assert call("GET", f"/files/{job.name}/topic.txt", Cookie=sid)[1] == b"x"
            for bad in (sid[:-1] + ("0" if sid[-1] != "0" else "1"), f"sid={web.session(int(time.time()) - 1)}",
                        "sid=", "sid=abc.def", "junk"):
                assert call("GET", "/", Cookie=bad)[0].status == 303, bad  # forged, expired or broken
            assert call("GET", "/", Host="evil.example", Cookie=sid)[0].status == 403
            assert call("POST", "/new", {"topic": "y"}, Cookie=sid, Origin="https://evil.example")[0].status == 403
            resp, _ = call("POST", "/logout", {}, Cookie=sid)
            assert resp.status == 303 and resp.getheader("Location") == "/login"
            assert "Max-Age=0" in resp.getheader("Set-Cookie")
        with env(DASHBOARD_PASSWORD=None, PUBLIC_HOST=None), dashboard() as (call, started, port):
            assert call("GET", "/")[0].status == 200  # no password set: this PC only, no sign-in
            assert call("GET", "/login")[0].getheader("Location") == "/"
            assert call("GET", "/", Host=public)[0].status == 403
    finally:
        web.LOGIN_DELAY = delay


def test_login_flood_waits_only_for_its_own_address():
    # A stranger's wrong guesses through the Funnel wait their turn; the owner, from another address, doesn't queue.
    delay, web.LOGIN_DELAY = web.LOGIN_DELAY, 0.6
    try:
        with env(DASHBOARD_PASSWORD="correct horse battery", PUBLIC_HOST=None), dashboard() as (call, started, port):
            flood = [threading.Thread(target=call, args=("POST", "/login", {"password": "wrong"}),
                                      kwargs={"X_Forwarded_For": "203.0.113.9"}) for _ in range(3)]
            for t in flood:
                t.start()
            time.sleep(0.1)
            t0 = time.time()
            resp, _ = call("POST", "/login", {"password": "correct horse battery"}, X_Forwarded_For="198.51.100.7")
            assert resp.status == 303 and time.time() - t0 < 0.5  # not behind the flood's 3 x 0.6 s
            for t in flood:
                t.join()
            t0 = time.time()
            assert call("POST", "/login", {"password": "wrong"}, X_Forwarded_For="198.51.100.7")[0].status == 401
            assert time.time() - t0 >= 0.6  # a wrong guess still costs its own address the delay
    finally:
        web.LOGIN_DELAY = delay


def test_change_password():
    d = Path(tempfile.mkdtemp())
    (d / ".env").write_text("A=1\nDASHBOARD_PASSWORD=old password 12\nB=2\n", encoding="utf-8")
    delay, env_file = web.LOGIN_DELAY, web.ENV_FILE
    web.LOGIN_DELAY, web.ENV_FILE = 0, d / ".env"
    try:
        with env(DASHBOARD_PASSWORD="old password 12", PUBLIC_HOST=None), dashboard() as (call, started, port):
            sid = call("POST", "/login", {"password": "old password 12"})[0].getheader("Set-Cookie").split(";")[0]
            page = call("GET", "/", Cookie=sid)[1].decode()
            assert 'href="/settings"' in page
            assert 'name="current"' in call("GET", "/settings", Cookie=sid)[1].decode()
            assert call("GET", "/settings")[0].getheader("Location") == "/login"  # signed out: no settings
            change = lambda **f: call("POST", "/settings", {"current": "old password 12", "new": "brand new pass",  # noqa: E731
                                                            "again": "brand new pass", **f}, Cookie=sid)
            for fields, message in (({"current": "nope"}, "Current password is wrong"),
                                    ({"new": "short", "again": "short"}, "12 or more characters"),
                                    ({"again": "something else"}, "do not match"),
                                    ({"new": " padded password ", "again": " padded password "}, "spaces")):
                resp, body = change(**fields)
                assert resp.status in (400, 403) and message in body.decode(), (fields, body)
            assert "old password 12" in (d / ".env").read_text(encoding="utf-8")
            resp, _ = change()
            assert resp.status == 303 and resp.getheader("Location") == "/settings?saved"
            assert (d / ".env").read_text(encoding="utf-8") == "A=1\nDASHBOARD_PASSWORD=brand new pass\nB=2\n"
            assert call("GET", "/", Cookie=sid)[0].status == 303  # every other device is signed out
            fresh = resp.getheader("Set-Cookie").split(";")[0]
            assert call("GET", "/", Cookie=fresh)[0].status == 200  # but not the one that changed it
            assert "Password changed" in call("GET", "/settings?saved", Cookie=fresh)[1].decode()
            assert call("POST", "/login", {"password": "old password 12"})[0].status == 401
            assert call("POST", "/login", {"password": "brand new pass"})[0].status == 303
    finally:
        web.LOGIN_DELAY, web.ENV_FILE = delay, env_file


def test_scene_images_switch():
    # Settings, even with no password: who draws scene images, saved to .env and used at once. The PC choices need
    # the image tools.
    d = Path(tempfile.mkdtemp())
    (d / ".env").write_text("A=1\nLOCAL_IMAGES=on\n", encoding="utf-8")
    env_file, local_dir = web.ENV_FILE, pipeline.LOCAL_DIR
    web.ENV_FILE, pipeline.LOCAL_DIR = d / ".env", d / "local"
    try:
        with env(DASHBOARD_PASSWORD=None, PUBLIC_HOST=None, LOCAL_IMAGES="on"), dashboard() as (call, started, port):
            assert 'href="/settings"' in call("GET", "/")[1].decode()
            text = call("GET", "/settings")[1].decode()
            assert 'value="pc" disabled' in text and "image tools first" in text and 'name="current"' not in text
            assert call("POST", "/settings/images", {"images": "pc"})[0].status == 400  # no tools yet
            (d / "local" / "bin").mkdir(parents=True)
            (d / "local" / "bin" / "sd-cli.exe").write_bytes(b"")
            assert 'value="auto" checked>' in call("GET", "/settings")[1].decode()  # the old "on" reads as auto
            for mode in ("pc", "cloud", "both", "auto"):
                resp, _ = call("POST", "/settings/images", {"images": mode})
                assert resp.status == 303 and resp.getheader("Location") == "/settings?images"
                assert os.environ["LOCAL_IMAGES"] == mode and pipeline.image_mode() == mode
                assert (d / ".env").read_text(encoding="utf-8") == f"A=1\nLOCAL_IMAGES={mode}\n"
                text = call("GET", "/settings?images")[1].decode()
                assert f'value="{mode}" checked>' in text and "Saved" in text
            assert call("POST", "/settings/images", {"images": "bogus"})[0].status == 400
    finally:
        web.ENV_FILE, pipeline.LOCAL_DIR = env_file, local_dir


def test_virality_shown():
    with dashboard() as (call, started, port):
        job = new_job("Flannan Isles: three keepers [76% viral]")
        assert ">Story · " in call("GET", "/")[1].decode() and "Topic 76%" in call("GET", "/")[1].decode()
        assert "Topic score 76%" in call("GET", f"/job/{job.name}")[1].decode()
        set_status(job, "rendered")
        (job / "scenes.json").write_text(json.dumps({**GOOD, "title": "Flannan Isles: three keepers vanished"}))
        page = call("GET", f"/job/{job.name}")[1].decode()
        score = pipeline.viral_score(job)
        assert f'Viral check <span class="score">{score}%</span>' in page and page.count('<ul class="checks">') == 2
        set_status(job, "done")
        gone = new_job("Gone [90% viral]")
        set_status(gone, "rejected")
        call("POST", "/jobs", {"do": "regen", f"job:{gone.name}": "1"})
        [again] = [j for j in runner.jobs() if j not in (job, gone)]
        assert pipeline.viral(again) == 90  # Regenerate keeps the topic's score


def test_thumbnail_panel():
    with dashboard() as (call, started, port):
        job = new_job("x")
        set_status(job, "rendered")
        (job / "scenes.json").write_text(json.dumps({**GOOD, "title": "Mothman: 1966", "thumbnail": "Red Eyes"}))
        (job / "scenes").mkdir()
        for n in range(1, 7):
            (job / "scenes" / f"{n:02d}.png").write_bytes(b"png")
        (job / "video.mp4").write_bytes(b"v")
        made, orig = [], (getattr(web.p, "make_thumbnail", None), getattr(web.p, "thumbnail_text", None))
        web.p.make_thumbnail = lambda j, scene=1, text=None: (made.append((scene, text)),
                                                              (j / "thumbnail.jpg").write_bytes(b"jpg"))[1]
        web.p.thumbnail_text = lambda j: "Red Eyes"
        try:
            page = call("GET", f"/job/{job.name}")[1].decode()
            assert f'action="/job/{job.name}/thumbnail"' in page and 'value="Red Eyes"' in page
            assert "No thumbnail yet" in page and page.count('<option value="') >= 6
            call("POST", f"/job/{job.name}/thumbnail", {"scene": "3", "text": " Red   eyes "})
            call("POST", f"/job/{job.name}/thumbnail", {"scene": "99", "text": "x"})  # no such scene
            call("POST", f"/job/{job.name}/thumbnail", {"scene": "two", "text": "x"})
            assert made == [(3, "Red eyes")]
            page = call("GET", f"/job/{job.name}")[1].decode()
            assert f'src="/files/{job.name}/thumbnail.jpg?v=' in page
            assert f'href="/files/{job.name}/thumbnail.jpg" download="mothman-1966-thumbnail.jpg"' in page
            import zipfile
            z = zipfile.ZipFile(io.BytesIO(call("GET", f"/job/{job.name}/assets.zip")[1]))
            assert "thumbnail.jpg" in z.namelist()
        finally:
            for name, fn in zip(("make_thumbnail", "thumbnail_text"), orig):
                setattr(web.p, name, fn) if fn else delattr(web.p, name)


def test_redo_all_images_in_a_new_palette():
    with dashboard() as (call, started, port):
        job = new_job("x")
        set_status(job, "rendered")
        (job / "scenes.json").write_text(json.dumps({**GOOD, "palette": "teal"}), encoding="utf-8")
        (job / "scenes").mkdir()
        for n in range(1, 7):
            (job / "scenes" / f"{n:02d}.png").write_bytes(b"png")
        for name in ("video.mp4", "narration.wav", "thumbnail.jpg"):
            (job / name).write_bytes(b"x")
        page = call("GET", f"/job/{job.name}")[1].decode()
        assert f'action="/job/{job.name}/restyle"' in page and 'name="palette"' in page and 'value="teal"' in page
        call("POST", f"/job/{job.name}/restyle", {"palette": " sickly   green "})
        data = json.loads((job / "scenes.json").read_text(encoding="utf-8"))
        assert data["palette"] == "sickly green" and started == [(runner.restyle_images, job)]  # in the background
        # Nothing is deleted up front: the finished video stays postable until every new image has arrived.
        assert get_status(job) == "rendered" and len(list((job / "scenes").glob("*.png"))) == 6
        assert all((job / f).exists() for f in ("narration.wav", "thumbnail.jpg", "video.mp4"))
        set_status(job, "done")  # posted: too late
        call("POST", f"/job/{job.name}/restyle", {"palette": "red"})
        assert json.loads((job / "scenes.json").read_text(encoding="utf-8"))["palette"] == "sickly green"


def test_youtube_button():
    with dashboard() as (call, started, port):
        job = new_job("x")
        set_status(job, "rendered")
        (job / "scenes.json").write_text(json.dumps({**GOOD, "title": "Mothman: 1966"}))
        (job / "video.mp4").write_bytes(b"v")
        token, orig = Path(tempfile.mkdtemp()) / "youtube_token.json", web.p.YOUTUBE_TOKEN
        web.p.YOUTUBE_TOKEN = token
        try:
            page = call("GET", f"/job/{job.name}")[1].decode()  # not connected yet: say how, no button
            assert f'action="/job/{job.name}/youtube"' not in page and "Connect YouTube" in page
            call("POST", f"/job/{job.name}/youtube", {})
            assert started == []
            token.write_text("{}", encoding="utf-8")
            page = call("GET", f"/job/{job.name}")[1].decode()
            assert f'action="/job/{job.name}/youtube"' in page and "Upload to YouTube" in page
            resp, _ = call("POST", f"/job/{job.name}/youtube", {})
            assert started == [(runner.upload_youtube, job)]  # in the background: an upload takes a while
            assert resp.getheader("Location") == "/"  # back home: the upload runs on its own
            (job / "youtube.txt").write_text("https://youtube.com/shorts/abc", encoding="utf-8")
            set_status(job, "done")
            page = call("GET", f"/job/{job.name}")[1].decode()
            assert 'href="https://youtube.com/shorts/abc"' in page and f'/job/{job.name}/youtube"' not in page
            call("POST", f"/job/{job.name}/youtube", {})
            assert len(started) == 1  # never twice
            # An episode up on YouTube whose playlist add failed: the next press only retries that (uploader.upload).
            (job / "episode.json").write_text('{"season": "survive-the-mothman", "n": 1}', encoding="utf-8")
            (job / "youtube.txt").write_text("https://youtube.com/watch?v=abc", encoding="utf-8")
            set_status(job, "rendered")
            assert web.youtube_link(job) == "https://youtube.com/watch?v=abc"
            call("POST", f"/job/{job.name}/youtube", {})
            assert started[1:] == [(runner.upload_youtube, job)]
            (job / "playlist.txt").write_text("PL1", encoding="utf-8")
            call("POST", f"/job/{job.name}/youtube", {})
            assert len(started) == 2  # in its playlist: nothing left to do
        finally:
            web.p.YOUTUBE_TOKEN = orig


def test_upload_kit_copies_text():
    import base64
    with dashboard() as (call, started, port):
        job = new_job("x")
        set_status(job, "rendered")
        (job / "scenes.json").write_text(json.dumps({**GOOD, "title": "Mothman: 1966", "caption": "Cap."}))
        (job / "video.mp4").write_bytes(b"v")
        resp, body = call("GET", f"/job/{job.name}")
        page = body.decode()
        for target in ("title", "post"):  # the title, and one description holding everything else
            assert f'data-copy="{target}"' in page, target
        assert 'data-copy="tags"' not in page and 'name="description"' in page
        assert 'class="panel cover"' in page and 'class="panel thumb"' not in page  # .thumb is the cards' 54 px box
        assert "7–9 PM in New York" in page  # when US viewers are on
        # The only script allowed is the copy helper itself, pinned by its hash: nothing else can run.
        script = page.split("<script>")[1].split("</script>")[0]
        digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        csp = resp.getheader("Content-Security-Policy")
        assert f"script-src 'sha256-{digest}'" in csp and "unsafe-inline" not in csp.split("script-src")[1]
        assert "navigator.clipboard" in script
        clip = new_job("Podcast")
        set_status(clip, "clips_ready")
        (clip / "layout.txt").write_text("fit", encoding="utf-8")
        (clip / "moments.json").write_text(json.dumps({"clips": [{"start": 1.0, "end": 9.0, "hook": "First",
                                                                  "caption": "c1", "hashtags": ["a"]}]}))
        page = call("GET", f"/job/{clip.name}")[1].decode()
        assert 'data-copy="title1"' in page and 'data-copy="cap1"' in page


def test_downloads():
    import zipfile
    with dashboard() as (call, started, port):
        job = new_job("x")
        set_status(job, "rendered")
        (job / "script.txt").write_text("The words.", encoding="utf-8")
        (job / "scenes.json").write_text(json.dumps({**GOOD, "title": "Flannan Isles: gone", "caption": "Cap."}))
        (job / "scenes").mkdir()
        (job / "scenes" / "01.png").write_bytes(b"png")
        (job / "video.mp4").write_bytes(b"video")
        page = call("GET", f"/job/{job.name}")[1].decode()
        assert f'href="/files/{job.name}/video.mp4" download="flannan-isles-gone.mp4"' in page
        assert f'href="/job/{job.name}/assets.zip"' in page
        resp, data = call("GET", f"/job/{job.name}/assets.zip")
        assert resp.status == 200 and resp.getheader("Content-Type") == "application/zip"
        assert f'filename="{job.name}.zip"' in resp.getheader("Content-Disposition")
        z = zipfile.ZipFile(io.BytesIO(data))
        assert sorted(z.namelist()) == ["post.txt", "scenes/01.png", "script.txt", "video.mp4"]
        assert z.read("video.mp4") == b"video" and z.read("post.txt").decode().startswith("Flannan Isles: gone #shorts #viralshorts #a\n\nCap.")
        clip = new_job("Podcast")
        set_status(clip, "clips_ready")
        (clip / "layout.txt").write_text("fit", encoding="utf-8")
        moments = [{"start": 1.0, "end": 9.0, "hook": "First", "caption": "c1", "hashtags": ["a"]},
                   {"start": 20.0, "end": 30.0, "hook": "Dropped", "caption": "c2", "hashtags": [], "dropped": True}]
        (clip / "moments.json").write_text(json.dumps({"clips": moments}), encoding="utf-8")
        (clip / "clips").mkdir()
        for m in moments:
            clips.clip_path(clip, m).write_bytes(b"clip")
        z = zipfile.ZipFile(io.BytesIO(call("GET", f"/job/{clip.name}/assets.zip")[1]))
        assert sorted(z.namelist()) == ["clips/" + clips.clip_path(clip, moments[0]).name, "post.txt"]
        assert "First" in z.read("post.txt").decode() and "Dropped" not in z.read("post.txt").decode()
        assert f'href="/job/{clip.name}/assets.zip"' in call("GET", f"/job/{clip.name}")[1].decode()
        early = new_job("y")
        assert call("GET", f"/job/{early.name}/assets.zip")[0].status == 404  # nothing finished yet


def test_fonts_are_served_from_here():
    # The CSP allows nothing from other sites, so the type is self-hosted; the sign-in page needs it too.
    with env(DASHBOARD_PASSWORD="correct horse battery", PUBLIC_HOST=None), dashboard() as (call, started, port):
        resp, data = call("GET", "/fonts/fira-sans-400.woff2")
        assert resp.status == 200 and data[:4] == b"wOF2" and resp.getheader("Content-Type") == "font/woff2"
        assert "max-age" in resp.getheader("Cache-Control")  # unlike videos, fonts may be cached
        for bad in ("/fonts/../web.py", "/fonts/nope.woff2", "/fonts/..%5Cweb.py"):
            assert call("GET", bad)[0].status == 404, bad
        css = call("GET", "/login")[1].decode()
        assert "@font-face" in css and "/fonts/fira-sans-400.woff2" in css and "Fira Sans" in css


def test_about_and_privacy_pages_are_public():
    # Google needs a home page and privacy policy URL to publish the YouTube sign-in app; they show nothing private.
    with env(DASHBOARD_PASSWORD="correct horse battery", PUBLIC_HOST=None), dashboard() as (call, started, port):
        about, privacy = (call("GET", path) for path in ("/about", "/privacy"))
        assert about[0].status == 200 and "Shorts Studio" in about[1].decode()
        text = privacy[1].decode()
        assert privacy[0].status == 200 and "youtube.upload" in text and "myaccount.google.com/permissions" in text
        assert "Log out" not in text and call("GET", "/")[0].status == 303  # everything else still needs sign-in


def test_public_link_needs_a_real_password():
    for values, ok in (({"PUBLIC_HOST": "pc.ts.net", "DASHBOARD_PASSWORD": None}, False),
                       ({"PUBLIC_HOST": None, "DASHBOARD_PASSWORD": "short"}, False),
                       ({"PUBLIC_HOST": "pc.ts.net", "DASHBOARD_PASSWORD": "twelve chars"}, True),
                       ({"PUBLIC_HOST": None, "DASHBOARD_PASSWORD": None}, True)):
        with env(**values):
            try:
                web.check_access()
                assert ok, values
            except SystemExit as e:
                assert not ok and str(e), values


def test_review_and_revise_at_the_end():
    with dashboard() as (call, started, port):
        job = new_job("x")
        set_status(job, "rendered")
        (job / "script.txt").write_text("Old words.", encoding="utf-8")
        (job / "scenes.json").write_text(json.dumps({**GOOD, "mood": "eerie"}), encoding="utf-8")
        for folder, files in (("scenes", [f"{n:02d}.png" for n in range(1, 7)]), ("clips", ["01.mp4"])):
            (job / folder).mkdir()
            for f in files:
                (job / folder / f).write_bytes(b"x")
        (job / "video.mp4").write_bytes(b"v")
        (job / "narration.wav").write_bytes(b"w")
        scenes = lambda: json.loads((job / "scenes.json").read_text(encoding="utf-8"))  # noqa: E731
        page = call("GET", f"/job/{job.name}")[1].decode()
        for action in ("save_post", "revise_script", "posted", "reject"):  # every part revisable on one page
            assert f'action="/job/{job.name}/{action}"' in page, action
        assert "/mood" not in page and ">Music<" not in page  # the music follows the story's mood by itself
        assert page.count(f'action="/job/{job.name}/regen"') == 6 and "Redo image" in page and "/rerender" not in page
        # The words around the video save as typed, with no re-render.
        # One description box: what is typed there is exactly what gets pasted, and its hashtags become the tags.
        call("POST", f"/job/{job.name}/save_post", {"title": " New title ",
                                                    "description": "New words.\r\n\r\n#one #two_three\r\n\r\nVoice: x"})
        assert (scenes()["title"], scenes()["description"], scenes()["hashtags"]) == (
            "New title", "New words.\n\n#one #two_three\n\nVoice: x", ["one", "two_three"])
        assert pipeline.caption(job) == "New words.\n\n#one #two_three\n\nVoice: x\nFormat: 3 facts"
        assert (Path(os.environ["KIT_DIR"]) / job.name / "post.txt").read_text(encoding="utf-8").startswith(
            "New title #shorts #viralshorts #one #two_three")  # the phone copy follows the edit
        # The title box shows the title to post, hashtags added; saving keeps the title itself, hashtags off its end
        assert 'value="New title #shorts #viralshorts #one #two_three"' in call("GET", f"/job/{job.name}")[1].decode()
        call("POST", f"/job/{job.name}/save_post", {"title": "New title #shorts #viralshorts #one #two_three",
                                                    "description": scenes()["description"]})
        assert scenes()["title"] == "New title"
        call("POST", f"/job/{job.name}/save_post", {"title": "  ", "description": ""})
        assert scenes()["title"] == "New title" and scenes()["description"]  # blanks are never saved
        call("POST", f"/job/{job.name}/describe", {})
        assert started[-1] == (runner.describe_post, job)  # Rewrite description: Gemini, in the background
        # One Fix all button fixes every failing viral check in one pass.
        assert page.count(f'action="/job/{job.name}/rework"') == 1 and "Fix all" in page
        call("POST", f"/job/{job.name}/rework", {})
        assert started[-1] == (runner.rework, job)
        started.clear()
        assert "/rerender" not in call("GET", f"/job/{job.name}")[1].decode()
        # Redone images wait for one Re-render, however many there are.
        call("POST", f"/job/{job.name}/regen", {"n": "2", "prompt": "a lighthouse"})
        call("POST", f"/job/{job.name}/mood", {"mood": "sad"})  # no such action any more
        assert started == [(runner.regen_scene, job, 2, "a lighthouse")] and scenes()["mood"] == "eerie"
        page = call("GET", f"/job/{job.name}")[1].decode()
        assert f'action="/job/{job.name}/rerender"' in page and "aren't in the video yet" in page
        call("POST", f"/job/{job.name}/rerender", {})
        assert get_status(job) == "images_ok" and started[-1] == (runner.advance, job)
        assert (job / "narration.wav").exists() and (job / "video.mp4").exists()  # the voice is kept
        # Remake: a changed script makes everything after it again.
        set_status(job, "rendered")
        call("POST", f"/job/{job.name}/revise_script", {"script": "  "})
        assert get_status(job) == "rendered" and (job / "script.txt").read_text(encoding="utf-8") == "Old words."
        call("POST", f"/job/{job.name}/revise_script", {"script": "New words."})
        assert get_status(job) == "script_ok" and (job / "script.txt").read_text(encoding="utf-8") == "New words."
        assert started[-1] == (runner.advance, job)
        assert not any((job / f).exists() for f in ("scenes.json", "scenes", "narration.wav", "clips", "video.mp4"))
        set_status(job, "done")  # posted: too late to revise
        call("POST", f"/job/{job.name}/revise_script", {"script": "Late words."})
        assert (job / "script.txt").read_text(encoding="utf-8") == "New words."


def test_find_best():
    with dashboard() as (call, started, port):
        runner.TOPICS.write_text("Queued one\n", encoding="utf-8")
        calls, orig = [], web.p.suggest_topics
        web.p.suggest_topics = lambda avoid, n=5, theme="", niche="", asked=(): (calls.append((avoid, theme)), [
            "Queued one: again", "Aswang: a hunter [85% viral]", "Tikbalang: a trickster [60% viral]"])[1]
        try:
            assert 'formaction="/find"' in call("GET", "/")[1].decode()
            call("POST", "/find", {"topic": "  "})  # an empty box searches the channel's niche
            assert started == [(runner._suggest, pipeline.DEFAULT_NICHE)]
            started.clear(), runner.SUGGESTING.clear(), runner.FINDING.clear()
            resp, _ = call("POST", "/find", {"topic": " Filipino\nhorror  stories "})
            assert resp.status == 303 and resp.getheader("Location") == "/"
            assert started == [(runner._suggest, "Filipino horror stories")]
            page = call("GET", "/")[1].decode()  # it takes seconds: the page says so and blocks a second search
            assert "Finding the best “Filipino horror stories” story" in page and 'formnovalidate disabled' in page
            assert 'http-equiv="refresh"' in page and "Asking Gemini for 5 fresh topics" not in page
            started.clear()
            runner._suggest("Filipino horror stories")
            [job] = runner.jobs()  # the best one starts at once; the score is not part of the topic
            assert (job / "topic.txt").read_text(encoding="utf-8") == "Aswang: a hunter" and pipeline.viral(job) == 85
            assert started == [(runner.advance, job)] and not runner.SUGGESTING.is_set()
            assert runner.TOPICS.read_text(encoding="utf-8") == "Queued one\nTikbalang: a trickster [60% viral]\n"
            assert calls == [(["Queued one"], "Filipino horror stories")]
            web.p.suggest_topics = lambda avoid, n=5, theme="", niche="", asked=(): []
            runner._suggest("zzz")
            page = call("GET", "/")[1].decode()
            assert "No story for “zzz” had its own Wikipedia article" in page and len(runner.jobs()) == 1
            assert "No story for" not in call("GET", "/")[1].decode()  # shown once
        finally:
            web.p.suggest_topics = orig
            runner.SUGGESTING.clear()
            runner.FINDING.clear()


def test_channel_niche():
    with dashboard() as (call, started, port):
        text = call("GET", "/")[1].decode()
        assert 'action="/niche"' in text and 'name="niche" rows="4" maxlength="200"' in text
        assert f'placeholder="{pipeline.DEFAULT_NICHE}"></textarea>' in text  # empty: the default niche applies
        assert "Updated by itself every Monday from your numbers and this week's trends. " in text  # not yet
        (pipeline.JOBS / ".last_niche").write_text('{"lantern": "2026-11-02"}', encoding="utf-8")
        assert "this week's trends; last on Nov 2. Your own edit" in call("GET", "/")[1].decode()
        resp, _ = call("POST", "/niche", {"niche": " Abandoned  <places>\nand ghost towns "})
        assert resp.status == 303 and resp.getheader("Location") == "/"
        assert runner.NICHE.read_text(encoding="utf-8") == "Abandoned <places> and ghost towns"
        assert '>Abandoned &lt;places&gt; and ghost towns</textarea>' in call("GET", "/")[1].decode()
        niches, orig = [], web.p.suggest_topics
        web.p.suggest_topics = lambda avoid, n=5, theme="", niche="", asked=(): (niches.append(niche), [])[1]
        try:
            runner._suggest()
            call("POST", "/niche", {"niche": "y" * 300})
            assert runner.NICHE.read_text(encoding="utf-8") == "y" * 200
            call("POST", "/niche", {"niche": "  "})  # empty: back to the default
            assert not runner.NICHE.exists()
            runner._suggest()
            assert niches == ["Abandoned <places> and ghost towns", ""]
        finally:
            web.p.suggest_topics = orig
        resp, _ = call("POST", "/niche", {"niche": "Evil"}, Origin="http://evil.example")
        assert resp.status == 403 and not runner.NICHE.exists()


def test_home_first_run_and_niche_find():
    with dashboard() as (call, started, port):
        home = call("GET", "/")[1].decode()
        # Nothing made yet: one clear way in instead of three empty columns.
        assert "Make your first Short" in home and 'id="turn"' not in home
        assert 'formaction="/find" formnovalidate' in home  # Find best works with the box empty
        assert '<form method="post" action="/find"><button class="primary">' in home  # and from the first-run panel
        assert '<button formaction="/topics/suggest">Suggest 5 topics' in home  # first run: one main button
        call("POST", "/find", {"topic": "  "})
        assert started == [(runner._suggest, pipeline.DEFAULT_NICHE)]  # no niche set: the default one
        runner.SUGGESTING.clear(), runner.FINDING.clear()
        runner.NICHE.write_text("US cryptids and folklore", encoding="utf-8")
        started.clear()
        call("POST", "/find", {"topic": ""})
        assert started == [(runner._suggest, "US cryptids and folklore")]  # the channel's niche
        runner.FINDING.clear()  # still asking (Suggest, not Find best): say why Find best waits
        page = call("GET", "/")[1].decode()
        assert "Gemini busy…" in page and 'formnovalidate disabled' in page
        runner.SUGGESTING.clear()
        set_status(new_job("x"), "done")
        home = call("GET", "/")[1].decode()
        assert "Make your first Short" not in home and 'id="turn"' in home
        assert "Finished videos land here" in home  # the board speaks the new flow
        assert '<button class="primary" formaction="/topics/suggest">Suggest 5 topics' in home  # jobs, empty queue


def test_start_next_topic_now():
    with dashboard() as (call, started, port):
        runner.TOPICS.write_text("First: a hook [80% viral]\nSecond\n", encoding="utf-8")
        page = call("GET", "/")[1]
        assert page.decode().count('action="/topics/start"') == 2  # every topic has one; past the first, on hover
        resp, _ = call("POST", "/topics/start", {"version": version(page)})
        [job] = runner.jobs()
        assert resp.status == 303 and resp.getheader("Location") == f"/?started={job.name}"  # home stays
        home = call("GET", f"/?started={job.name}")[1].decode()
        assert f'id="j-{job.name}"' in home and f"#j-{job.name} {{ view-transition-name: started;" in home
        assert "@view-transition { navigation: auto; }" in home  # page swaps cross-fade, the topic flies over
        for bad in ("x%3C%2Fstyle%3E", "nope", ""):  # a made-up or unsafe name adds nothing
            assert "animation: arrived" not in call("GET", f"/?started={bad}")[1].decode()
        assert (job / "topic.txt").read_text(encoding="utf-8") == "First: a hook"  # the score is not part of it
        assert pipeline.viral(job) == 80  # but it stays with the job
        assert started == [(runner.advance, job)] and runner.TOPICS.read_text(encoding="utf-8") == "Second\n"
        resp, _ = call("POST", "/topics/start", {"version": version(page)})  # stale page: the list has moved on
        assert resp.status == 303 and resp.getheader("Location") == "/" and len(runner.jobs()) == 1
        runner.TOPICS.write_text("", encoding="utf-8")
        assert 'action="/topics/start"' not in call("GET", "/")[1].decode()


def test_start_any_topic_or_all():
    with dashboard() as (call, started, port):
        runner.TOPICS.write_text("First\nSecond: a hook\nThird\n", encoding="utf-8")
        page = call("GET", "/")[1]
        text = page.decode()
        # rows 2+ have the first row's Start now under their hook; with a mouse, a row shows it, in the first row's
        # colors, only when hovered (the user: "if not hovered it must be like the 2 and rest")
        assert text.count('<div class="when go">') == 2 and 'aria-label="Start Second now"' in text
        assert ".queue li:not(:first-child):is(:hover, :focus-within) { background: var(--amber-soft); }" in text
        assert 'formaction="/topics/start_all">Start all' in text
        call("POST", "/topics/start", {"version": version(page), "n": "1"})
        [job] = runner.jobs()
        assert (job / "topic.txt").read_text(encoding="utf-8") == "Second: a hook"
        assert runner.TOPICS.read_text(encoding="utf-8") == "First\nThird\n"
        page = call("GET", "/")[1]
        for bad in ("9", "-1", "x"):  # no such topic: nothing starts
            call("POST", "/topics/start", {"version": version(page), "n": bad})
        assert len(runner.jobs()) == 1
        call("POST", "/topics/start_all", {"version": "stale"})  # a page from before the list changed: nothing
        assert len(runner.jobs()) == 1
        resp, _ = call("POST", "/topics/start_all", {"version": version(page)})
        assert resp.status == 303 and runner.TOPICS.read_text(encoding="utf-8") == ""
        assert sorted((j / "topic.txt").read_text(encoding="utf-8") for j in runner.jobs()) == [
            "First", "Second: a hook", "Third"] and len(started) == 3
        assert "Start all" not in call("GET", "/")[1].decode()  # nothing left to start


def test_studio_board():
    with dashboard() as (call, started, port):
        waiting, done, gone = new_job("<b>Wait</b>"), new_job("Done one"), new_job("Gone one")
        (waiting / "script.txt").write_text("s")
        (waiting / "scenes").mkdir()
        (waiting / "scenes" / "01.png").write_bytes(b"png")
        set_status(done, "done")
        set_status(gone, "rejected")
        busy = new_job("Busy one")
        runner.TOPICS.write_text("Tunguska event: the sky exploded [82% viral]\nPlain topic\n", encoding="utf-8")
        runner.BUSY.add(busy.name)
        try:
            home = call("GET", "/")[1].decode()
        finally:
            runner.BUSY.discard(busy.name)
        column = lambda cid: re.findall(r'<a href="/job/([\w-]+)"', home.split(f'id="{cid}"')[1].split("</section>")[0])
        assert column("turn") == [waiting.name] and column("busy") == [busy.name]
        assert column("done") == [gone.name]  # posted ones are in the archive; rejected ones sit folded here
        archive = call("GET", "/archive")[1].decode()
        assert f'href="/job/{done.name}"' in archive and gone.name not in archive and "Deleted " in archive
        assert 'href="/archive"' in call("GET", "/settings")[1].decode()
        assert "&lt;b&gt;Wait&lt;/b&gt;" in home and "<b>Wait" not in home
        assert f'src="/files/{waiting.name}/scenes/01.png?v=' in home  # a story's first scene is its thumbnail
        assert "<b>Tunguska event</b>" in home and ">82%<" in home and "<b>Plain topic</b>" in home
        assert 'action="/new"' in home and 'formaction="/topics/suggest"' in home and 'id="clips"' in home
        assert "/static/" not in home  # nothing to fetch: icons are inline, fonts are the system's


def test_delete_from_list():
    with dashboard() as (call, started, port):
        gone, active = new_job("gone"), new_job("active")
        set_status(gone, "rejected")
        text = call("GET", "/")[1].decode()
        assert text.count('/delete"') == 1 and f'action="/job/{gone.name}/delete"' in text and "<details" in text
        assert f'action="/job/{gone.name}/delete"' in call("GET", f"/job/{gone.name}")[1].decode()
        assert '/delete"' not in call("GET", f"/job/{active.name}")[1].decode()
        resp, _ = call("POST", f"/job/{active.name}/delete", {})
        assert resp.status == 303 and resp.getheader("Location") == "/" and active.exists()
        resp, _ = call("POST", f"/job/{gone.name}/delete", {}, Origin="http://evil.example")
        assert resp.status == 403 and gone.exists()
        resp, _ = call("POST", f"/job/{gone.name}/delete", {})
        assert resp.status == 303 and resp.getheader("Location") == "/" and not gone.exists()
        assert runner.jobs() == [active]


def test_ad_check_on_every_review():
    with dashboard() as (call, started, port):
        job = new_job("x")
        (job / "script.txt").write_text("The corpse lay in blood.", encoding="utf-8")
        assert "Can limit ads: corpse, blood." in call("GET", f"/job/{job.name}")[1].decode()
        (job / "script.txt").write_text("Three keepers vanished.", encoding="utf-8")
        assert "Ad check: no words that limit ads" in call("GET", f"/job/{job.name}")[1].decode()
        set_status(job, "script_ok")
        scenes = {**GOOD, "scenes": [*GOOD["scenes"][:5], {"narration": "n", "image_prompt": "a gory scene"}]}
        (job / "scenes.json").write_text(json.dumps(scenes), encoding="utf-8")
        (job / "scenes").mkdir()
        for n in range(1, 7):
            (job / "scenes" / f"{n:02d}.png").write_bytes(b"png")
        assert "Can limit ads: gory." in call("GET", f"/job/{job.name}")[1].decode()  # image prompts are checked
        set_status(job, "rendered")
        (job / "scenes.json").write_text(json.dumps({**GOOD, "title": "Fuck this lighthouse"}), encoding="utf-8")
        page = call("GET", f"/job/{job.name}")[1].decode()
        assert "Can limit ads: fuck." in page and "Made for kids = No" in page


def test_approve_all():
    with dashboard() as (call, started, port):
        script, images, video, stalled = new_job("s"), new_job("i"), new_job("v"), new_job("e")
        (script / "script.txt").write_text("Draft", encoding="utf-8")
        set_status(images, "script_ok")
        (images / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
        (images / "scenes").mkdir()
        for n in range(1, 7):
            (images / "scenes" / f"{n:02d}.png").write_bytes(b"png")
        set_status(video, "rendered")  # a video still needs you to post it
        (video / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
        home = call("GET", "/")[1].decode()
        form = home.split('id="turn"')[1].split("</form>")[0]
        names = re.findall(r'name="job:([\w-]+)"', form)
        assert "Approve all 2" in form and sorted(names) == sorted([script.name, images.name])
        late = new_job("late")  # landed after the page loaded: never approved unseen
        (late / "script.txt").write_text("Unseen", encoding="utf-8")
        resp, _ = call("POST", "/jobs", {"do": "approve", **{f"job:{n}": "1" for n in names}})
        assert resp.status == 303 and resp.getheader("Location") == "/"
        assert get_status(script) == "script_ok" and get_status(images) == "images_ok"
        assert (script / "script.txt").read_text(encoding="utf-8") == "Draft"
        assert get_status(late) == "drafted" and get_status(video) == "rendered" and get_status(stalled) == "drafted"
        assert sorted(started) == sorted([(runner.advance, script), (runner.advance, images)])
        call("POST", "/jobs", {"do": "approve", f"job:{script.name}": "1", "job:..": "1", "job:nope": "1"})
        assert len(started) == 2  # a double submit or a bad name does nothing


def test_pick_delete_regenerate():
    with dashboard() as (call, started, port):
        posted, gone, clip, active = new_job("Posted one"), new_job("Gone one"), new_job("Clip one"), new_job("active")
        set_status(posted, "done")
        set_status(gone, "rejected")
        set_status(clip, "done")
        (clip / "layout.txt").write_text("fit", encoding="utf-8")
        home = call("GET", "/")[1].decode()
        assert home.count('form="pick"') == 1 and " checked" not in home  # only Rejected: posted ones are archived
        picked = call("GET", "/?pick=all")[1].decode()
        assert picked.count(" checked") == 1 and '<details class="folded" open>' in picked
        resp, _ = call("POST", "/jobs", {"do": "regen", f"job:{gone.name}": "1", f"job:{clip.name}": "1",
                                         f"job:{active.name}": "1"})
        assert resp.status == 303 and resp.getheader("Location") == "/"
        [new] = [j for j in runner.jobs() if j not in (posted, gone, clip, active)]
        assert (new / "topic.txt").read_text(encoding="utf-8") == "Gone one" and started == [(runner.advance, new)]
        assert gone.exists()  # the old one stays until you delete it
        ticked = {"do": "delete", f"job:{posted.name}": "1", f"job:{clip.name}": "1", f"job:{active.name}": "1"}
        resp, _ = call("POST", "/jobs", ticked, Origin="http://evil.example")
        assert resp.status == 403 and posted.exists()
        call("POST", "/jobs", ticked)
        assert not posted.exists() and not clip.exists() and active.exists() and gone.exists()


@contextmanager
def skits_folder():
    """Roommate Wars' topics, niche and token in a temp dir, never the repo's channels/skits."""
    import channels, dataclasses
    d, orig = Path(tempfile.mkdtemp()), channels.CHANNELS["skits"]
    channels.CHANNELS["skits"] = dataclasses.replace(orig, folder=d)
    try:
        yield d
    finally:
        channels.CHANNELS["skits"] = orig


SKITS = "channel=skits"


def test_channel_cookie_switches_home():
    with dashboard() as (call, started, port), skits_folder():
        new_job("The Mothman")
        new_job("The fridge prank", channel="skits")
        home = call("GET", "/")[1].decode()  # no cookie: Lantern Tales
        assert "The Mothman" in home and "The fridge prank" not in home
        assert 'aria-current="true">Lantern Tales<' in home and ">Roommate Wars<" in home
        resp, _ = call("POST", "/channel", {"key": "skits"})
        cookie = resp.getheader("Set-Cookie")
        assert resp.status == 303 and resp.getheader("Location") == "/"
        assert cookie.startswith("channel=skits; Path=/") and "HttpOnly" in cookie and "SameSite=Lax" in cookie
        assert "Secure" not in cookie  # this PC over plain http
        home = call("GET", "/", Cookie=SKITS)[1].decode()
        assert "The fridge prank" in home and "The Mothman" not in home
        assert 'aria-current="true">Roommate Wars<' in home and 'aria-current="true">Lantern Tales<' not in home
        public = "my-pc.tail1234.ts.net"
        with env(PUBLIC_HOST=public):  # over the Funnel link the cookie is HTTPS-only, like the session's
            resp, _ = call("POST", "/channel", {"key": "lantern"}, Host=public)
            assert "Secure" in resp.getheader("Set-Cookie")


def test_unknown_channel_key_ignored():
    with dashboard() as (call, started, port):
        new_job("The Mothman")
        for key in ("cooking", "", "skits; Path=/evil"):
            resp, _ = call("POST", "/channel", {"key": key})
            assert resp.status == 303 and resp.getheader("Location") == "/" and not resp.getheader("Set-Cookie"), key
        home = call("GET", "/", Cookie="channel=cooking")[1].decode()  # a stale or forged cookie: Lantern Tales
        assert "The Mothman" in home and 'aria-current="true">Lantern Tales<' in home


def test_new_story_tags_selected_channel():
    with dashboard() as (call, started, port), skits_folder():
        call("POST", "/new", {"topic": "The fridge prank"}, Cookie=SKITS)
        [skit_job] = runner.jobs()
        assert (skit_job / "channel.txt").read_text(encoding="utf-8") == "skits"
        assert started == [(runner.advance, skit_job)]
        call("POST", "/new", {"topic": "The Mothman"})
        [lantern_job] = [j for j in runner.jobs() if j != skit_job]
        assert not (lantern_job / "channel.txt").exists()
        set_status(skit_job, "rejected")
        call("POST", "/jobs", {"do": "regen", f"job:{skit_job.name}": "1"}, Cookie=SKITS)
        [again] = [j for j in runner.jobs() if j not in (skit_job, lantern_job)]
        assert (again / "channel.txt").read_text(encoding="utf-8") == "skits"  # Regenerate keeps the channel


def test_forms_keep_the_channel_they_were_shown_in():
    # Tab A shows Lantern Tales; tab B switched this device's cookie to Roommate Wars. Tab A's forms still act on
    # Lantern: no skit made from a Lantern topic, no Lantern niche written over the skits' one.
    with dashboard() as (call, started, port), skits_folder() as d:
        runner.TOPICS.write_text("Lantern topic\n", encoding="utf-8")
        home = call("GET", "/")[1].decode()
        assert home.count('name="channel" value="lantern"') >= 4  # new story, niche, suggest, each topic's forms
        call("POST", "/new", {"topic": "The Mothman", "channel": "lantern"}, Cookie=SKITS)
        [job] = runner.jobs()
        assert not (job / "channel.txt").exists()
        call("POST", "/niche", {"niche": "US cryptids", "channel": "lantern"}, Cookie=SKITS)
        assert runner.NICHE.read_text(encoding="utf-8") == "US cryptids" and not (d / "niche.txt").exists()
        call("POST", "/topics/start", {"version": version(home.encode()), "channel": "lantern"}, Cookie=SKITS)
        assert any((j / "topic.txt").read_text(encoding="utf-8") == "Lantern topic" and not (j / "channel.txt").exists()
                   for j in runner.jobs())
        skits_home = call("GET", "/", Cookie=SKITS)[1].decode()
        assert 'name="channel" value="skits"' in skits_home and 'name="channel" value="lantern"' not in skits_home


def test_up_next_per_channel():
    with dashboard() as (call, started, port), skits_folder() as d:
        runner.TOPICS.write_text("Lantern topic\n", encoding="utf-8")
        (d / "topics.txt").write_text("Skit one\nSkit two\nSkit three\n", encoding="utf-8")
        home = call("GET", "/", Cookie=SKITS)[1].decode()
        assert "Skit one" in home and "Lantern topic" not in home
        assert "Suggest 5 topics" in home and "Start skit" in home and 'formaction="/find"' in home
        resp, _ = call("POST", "/topics/remove", {"version": version(home.encode()), "n": "1"}, Cookie=SKITS)
        assert (d / "topics.txt").read_text(encoding="utf-8") == "Skit one\nSkit three\n"
        assert runner.TOPICS.read_text(encoding="utf-8") == "Lantern topic\n"
        home = call("GET", "/", Cookie=SKITS)[1].decode()
        call("POST", "/topics/start", {"version": version(home.encode())}, Cookie=SKITS)
        [job] = runner.jobs()
        assert (job / "topic.txt").read_text(encoding="utf-8") == "Skit one"
        assert (job / "channel.txt").read_text(encoding="utf-8") == "skits"
        assert (d / "topics.txt").read_text(encoding="utf-8") == "Skit three\n" and started == [(runner.advance, job)]
        try:  # Find best with the box empty: the best skit in the skits' niche (unset: the default)
            call("POST", "/find", {"topic": ""}, Cookie=SKITS)
            assert started[-1] == (runner._suggest, web.skit.DEFAULT_NICHE, "skits")
        finally:
            runner.SUGGESTING.clear()
        home = call("GET", "/", Cookie=SKITS)[1].decode()
        try:
            call("POST", "/topics/suggest", {"version": version(home.encode())}, Cookie=SKITS)
            assert started[-1] == (runner._suggest, "", "skits")
        finally:
            runner.SUGGESTING.clear()  # the stubbed start never runs _suggest, which would clear it
        call("POST", "/niche", {"niche": "office pranks"}, Cookie=SKITS)
        assert (d / "niche.txt").read_text(encoding="utf-8") == "office pranks" and not runner.NICHE.exists()
        assert ">office pranks</textarea>" in call("GET", "/", Cookie=SKITS)[1].decode()
        lantern = call("GET", "/")[1].decode()
        assert "Lantern topic" in lantern and "Skit three" not in lantern and "Suggest 5 topics" in lantern
        assert ">office pranks</textarea>" not in lantern


def test_skit_page_shows_lines_and_checks():
    import skit
    scene = pipeline.ROOT / "channels" / "skits" / "test_scene.json"
    with dashboard() as (call, started, port), skits_folder() as d:
        job = new_job("The fridge prank", channel="skits")
        data = json.loads(scene.read_text(encoding="utf-8"))
        data["lines"][1]["tone"] = "deadpan"
        (job / "skit.json").write_text(json.dumps(data), encoding="utf-8")
        (job / "video.mp4").write_bytes(b"v")
        (job / "thumbnail.jpg").write_bytes(b"jpg")
        set_status(job, "rendered")
        page = call("GET", f"/job/{job.name}")[1].decode()
        first = data["lines"][0]
        assert f"<b>{first['who']}:</b> {web.esc(first['say'])}" in page and f"{first['face']} · {first['do']}" in page
        assert "deadpan" in page
        results = skit.skit_checks(data)
        assert len(results) == 8 and not all(ok for ok, _ in results)  # the test scene is too short to pass
        for ok, msg in results:
            assert web.esc(msg) in page, msg
        assert f'action="/job/{job.name}/rework_skit"' in page and "Rework script" in page
        assert f'src="/files/{job.name}/video.mp4"' in page and f'src="/files/{job.name}/thumbnail.jpg' in page
        assert f'href="/job/{job.name}/assets.zip"' in page and "Can't show this step" not in page
        assert 'value="He thought the fridge was screaming #shorts' in page  # the title to copy, hashtags added
        assert "characters: the Shorts feed" in page and "Names a place" not in page  # a gag needs no searched name
        assert f'action="/job/{job.name}/youtube"' not in page and "--channel skits" in page  # not connected yet
        (d / "youtube_token.json").write_text("{}", encoding="utf-8")
        page = call("GET", f"/job/{job.name}")[1].decode()
        assert f'action="/job/{job.name}/youtube"' in page
        call("POST", f"/job/{job.name}/youtube", {})
        assert started == [(runner.upload_youtube, job)]
        call("POST", f"/job/{job.name}/rework_skit", {})
        assert started[-1] == (runner.rework_skit, job)
        lantern = new_job("The Mothman")
        set_status(lantern, "rendered")
        call("POST", f"/job/{lantern.name}/rework_skit", {})  # never on a Lantern story
        assert started[-1] == (runner.rework_skit, job) and len(started) == 2


def test_episode_short_page():
    # A Lantern Short cut from an episode has skit.json, not scenes.json: its page and card are a skit's, with no
    # Rework script (its lines are the episode's).
    say = lambda text, **kw: {"who": "You", "say": text, "face": "scared", "do": "none", "sfx": "", "where": "TNT area",
                              "show": "", "reveal": False, "chapter": 1, "narrated": True, **kw}
    data = {"title": "Mothman Legend: who is behind you?", "description": "Run.", "tags": ["LanternTales", "mothman"],
            "thumb": "Behind You", "locations": {"TNT area": "bunkers"}, "props": {},
            "lines": [say("A shape stands behind you.", do="jump"), say("You do not turn around.")],
            "episode_label": "Full episode: Survive the Mothman Ep. 3"}
    with dashboard() as (call, started, port):
        job = new_job("Survive the Mothman Ep. 3: A shape stands behind you.")
        (job / "from_episode.json").write_text('{"season": "survive-the-mothman", "n": 3, "episode_job": "ep"}')
        (job / "skit.json").write_text(json.dumps(data), encoding="utf-8")
        set_status(job, "script_ok")
        assert "Can't show this step" not in call("GET", f"/job/{job.name}")[1].decode()
        (job / "video.mp4").write_bytes(b"v")
        (job / "thumbnail.jpg").write_bytes(b"jpg")
        set_status(job, "rendered")
        page = call("GET", f"/job/{job.name}")[1].decode()
        assert "Can't show this step" not in page and "<b>You:</b> A shape stands behind you." in page
        assert 'value="Mothman Legend: who is behind you? #shorts #viralshorts #mothman"' in page
        assert f'src="/files/{job.name}/video.mp4"' in page and "rework_skit" not in page
        assert f'src="/files/{job.name}/thumbnail.jpg' in call("GET", "/")[1].decode()  # its card
        call("POST", f"/job/{job.name}/rework_skit", {})  # nor by its route
        assert not [s for s in started if s[0] == runner.rework_skit], started
        # Cut before its reveal and ending on the episode's card, it fails Reveal, Subscribe and Length by design:
        # those are left out. It says what it is and where it is from.
        for msg in ("Reveal", "subscribe line", "Subscribe line", "Length:"):
            assert msg not in page, msg
        assert "Cold open:" in page and "Props:" in page and "Short · Ep. 3 · " in page
        assert "From Ep. 3" in page  # its episode's job is gone
        ep = new_job("Survive the Mothman Ep. 3")
        (job / "from_episode.json").write_text(json.dumps({"season": "survive-the-mothman", "n": 3,
                                                           "episode_job": ep.name}), encoding="utf-8")
        page = call("GET", f"/job/{job.name}")[1].decode()
        assert f'From <a href="/job/{ep.name}">Survive the Mothman Ep. 3</a>' in page
        assert "Short · Ep. 3 · " in call("GET", "/")[1].decode()


def test_pinned_comment_to_copy():
    scene = pipeline.ROOT / "channels" / "skits" / "test_scene.json"
    with dashboard() as (call, started, port), skits_folder():
        lantern, sk = new_job("The Mothman"), new_job("The fridge prank", channel="skits")
        (lantern / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
        (sk / "skit.json").write_text(scene.read_text(encoding="utf-8"), encoding="utf-8")
        for job in (lantern, sk):
            (job / "video.mp4").write_bytes(b"v")
            set_status(job, "rendered")
            assert "Pinned comment" not in call("GET", f"/job/{job.name}")[1].decode()  # none yet: nothing shown
            (job / "comment.txt").write_text("Would <you> fall for it?", encoding="utf-8")
            page = call("GET", f"/job/{job.name}")[1].decode()
            assert "Pinned comment" in page and "Would &lt;you&gt; fall for it?</textarea>" in page


def test_each_channel_tops_home_with_its_own_numbers():
    from datetime import datetime, timezone
    vids = {"UClantern": [{"id": "a", "title": "Skin-walkers", "url": "https://youtube.com/shorts/a", "views": 9000,
                           "likes": 9, "per_day": 2800.0, "published": datetime(2026, 10, 29, tzinfo=timezone.utc)}],
            "UCskits": [{"id": "s", "title": "Candy bowl", "url": "https://youtube.com/shorts/s", "views": 1201,
                         "likes": 5, "per_day": 600.0, "published": datetime(2026, 10, 28, tzinfo=timezone.utc)}]}
    orig = (web.analytics.videos, web.analytics.configured_channel, web.analytics.subscribers)
    web.analytics.configured_channel = lambda key="lantern": {"lantern": "UClantern", "skits": "UCskits"}[key]
    web.analytics.videos = lambda channel_id=None, **kw: vids[channel_id]
    web.analytics.subscribers = lambda channel_id: {"UClantern": "28", "UCskits": "1"}[channel_id]
    try:
        with dashboard() as (call, started, port), skits_folder():
            lantern = call("GET", "/")[1].decode().split('class="strip"')[1].split("</section>")[0]
            skits = call("GET", "/", Cookie=SKITS)[1].decode().split('class="strip"')[1].split("</section>")[0]
            assert "<b>28</b> subscribers" in lantern and "<b>1</b> subscriber<" in skits  # each its own followers
            assert "Skin-walkers" in lantern and "Candy bowl" not in lantern and 'href="/analytics"' in lantern
            assert "Candy bowl" in skits and "1,201" in skits and "Skin-walkers" not in skits
            assert 'href="/analytics"' not in skits  # the full analytics page is Lantern's
            # the bar is the true share of 10M, not a stepped scale: 1,201 views is 0.01%
            assert 'style="width:0.01%"' in skits and "0.01% of 10M to earn" in skits
            assert 'style="width:0.09%"' in lantern  # 9,000
    finally:
        web.analytics.videos, web.analytics.configured_channel, web.analytics.subscribers = orig


def test_rising_rivals_on_each_home():
    orig = (web.analytics.configured_channel, web.analytics.videos, web.analytics.rivals)
    web.analytics.videos = lambda **kw: []
    web.analytics.rivals = lambda key, wait=False: [
        {"id": "b", "title": f"{key} <hit>", "channel": "Other & co", "views": 6000, "per_day": 2000.0,
         "published": "2026-10-28T12:00:00+00:00", "url": "https://youtube.com/shorts/b"}]
    try:
        with dashboard() as (call, started, port), skits_folder():
            web.analytics.configured_channel = lambda key="lantern": ""
            assert "Rising in your niche" not in call("GET", "/")[1].decode()  # no channel connected: nothing
            web.analytics.configured_channel = lambda key="lantern": "UC" + key
            home, skits = call("GET", "/")[1].decode(), call("GET", "/", Cookie=SKITS)[1].decode()
            assert "Rising in your niche" in home and "lantern &lt;hit&gt;" in home and "skits &lt;hit&gt;" in skits
            assert 'href="https://youtube.com/shorts/b" target="_blank"' in home and "Other &amp; co" in home
            assert "<b>2,000</b>/day" in home
    finally:
        web.analytics.configured_channel, web.analytics.videos, web.analytics.rivals = orig


def office_desk(body: str, key: str) -> str:
    """One worker's desk on /office, from its section to the next desk or the waiting shelf."""
    return re.split(r'<section class="desk|<aside', body.split(f'id="w-{key}"')[1])[0]


@contextmanager
def quiet_scout(*looking):
    """Only these channels' rival looks running: earlier tests leave real ones going in background threads."""
    busy, web.analytics._rivals_busy = web.analytics._rivals_busy, set(looking)
    try:
        yield
    finally:
        web.analytics._rivals_busy = busy


def busy_job(topic, status, line, channel="lantern"):
    job = new_job(topic, channel=channel)
    set_status(job, status)
    runner.log(job, line)
    runner.BUSY.add(job.name)
    return job


def test_office_idle():
    # No jobs: six idle workers, each a link that opens its window; the page refreshes every 4 s with no new script.
    with dashboard() as (call, started, port), quiet_scout():
        body = call("GET", "/office")[1].decode()
        assert '<meta http-equiv="refresh" content="4">' in body and "0 of 6 at work" in body
        for key in web.WORKERS:
            desk = office_desk(body, key)
            assert 'class="desk idle"' in body.split(f'id="w-{key}"')[0][-40:] and "Idle · " in desk
            assert f'href="/office?open={key}#pop-{key}"' in desk and 'aria-label="' in desk
        assert re.findall(r"<script[^>]*>(.*?)</script>", body, re.S) == [web.COPY_JS]
        assert "Nothing waiting" in body and 'class="pop"' not in body
        assert 'href="/office">Office</a>' in call("GET", "/")[1].decode()  # the nav link, next to Settings


def test_office_desks_and_shelf():
    # Each running job sits at the worker its last log line names (else its step), with its title, step and track,
    # linked to its page; two at one desk stack as tickets; one waiting its drawing turn sits on the shelf.
    with dashboard() as (call, started, port), quiet_scout("skits"):
        jobs = {"writer": busy_job("Dyatlov <Pass>", "drafted", "Writing script with Gemini…"),
                "artist": busy_job("Mothman", "script_ok", "Image 3/6 done"),
                "voice": busy_job("Thermostat", "script_ok", "Making the voices (Chatterbox)…", "skits"),
                "editor": busy_job("Fridge war", "images_ok", "Drawing the frames…", "skits"),  # render, not art
                "publisher": busy_job("Flannan Isles", "rendered", "Uploading to YouTube: 62%")}
        second = busy_job("Skinwalker", "script_ok", "Drawing scene images on this PC (about 90 s each)…")  # after M
        waiting = busy_job("Wendigo", "script_ok", "Waiting for another video's images to finish…")
        runner.SUGGESTING.set()
        try:
            body = call("GET", "/office")[1].decode()
        finally:
            runner.SUGGESTING.clear()
            runner.BUSY.clear()
        for key, job in jobs.items():
            desk = office_desk(body, key)
            assert f'href="/job/{job.name}"' in desk and 'class="track work"' in desk, key
            assert esc_line(runner.read_log(job, 1)[0]) in desk, key
        assert "Dyatlov &lt;Pass&gt;" in office_desk(body, "writer") and "<Pass>" not in body
        assert "Roommate Wars" in office_desk(body, "voice") and "ch-skits" in office_desk(body, "voice")
        artist = office_desk(body, "artist")
        assert 'class="tix"' in artist and f'href="/job/{second.name}"' in artist and "2 jobs" in artist
        assert "drawing images for “Mothman” (3/6), and 1 more" in artist
        scout = office_desk(body, "scout")  # Suggest in the bubble; the rival look stacks as a ticket
        assert "Asking Gemini for fresh topics" in scout and "rising Shorts for Roommate Wars" in scout
        assert 'class="tix"' in scout and "6 of 6 at work" in body
        shelf = body.split('class="panel shelf"')[1]
        assert f'href="/job/{waiting.name}"' in shelf and "Waiting for its turn on the graphics card" in shelf
        assert waiting.name not in artist


def esc_line(line: str) -> str:
    """A log line as the page shows it: no timestamp, escaped."""
    return web.esc(line.split("  ", 1)[-1])


def test_office_popup():
    # ?open=<worker> opens that worker's window above it, with each job's last log lines; anything else opens none.
    # The Scout at work leaves the others' windows as they are (idle: what they do).
    with dashboard() as (call, started, port), quiet_scout("lantern"):
        job = busy_job("Mothman", "script_ok", "Generating scene images with Cloudflare…")
        for line in ("Image 1/6 done", "Image 2/6 <done>"):
            runner.log(job, line)
        try:
            body = call("GET", "/office?open=artist")[1].decode()
            idle = call("GET", "/office?open=writer")[1].decode()
            bogus = call("GET", "/office?open=%3Cscript%3E")[1].decode()
        finally:
            runner.BUSY.clear()
        pop = body.split('<section class="pop" id="pop-artist"')[1].split("</section>")[0]
        assert 'aria-labelledby="pop-artist-h"' in pop and f'href="/job/{job.name}"' in pop
        assert "Generating scene images with Cloudflare…" in pop and "Image 2/6 &lt;done&gt;" in pop
        assert 'href="/office#w-artist"' in pop and body.count('class="pop"') == 1
        assert 'content="4"' in body  # the refresh reloads this URL, so the window stays open and live
        writer = idle.split('id="pop-writer"')[1].split("</section>")[0]
        assert "Writes each story" in writer and "Idle · dozing" in writer
        assert 'class="pop"' not in bogus and "&lt;script&gt;" not in bogus


@contextmanager
def seasons():
    """Both channels' seasons in a temp dir, never the repo's: Survive the Mothman (Lantern, 2 of 6 made, with its
    article) and Prank War: The Thermostat (Roommate Wars, 2 of 7). Gemini's facts check answers "all hold"."""
    import episode, series, test_episode as te
    d, orig = Path(tempfile.mkdtemp()), (series.seasons_dir, pipeline.gemini)
    series.seasons_dir = lambda key: d / key / "seasons"
    pipeline.gemini = lambda prompt, json_mode=False, images=(): '{"problems": []}'
    episode._problems.cache_clear()
    for key, season in (("lantern", te.lantern_season()), ("skits", te.skit_season())):
        folder = series.seasons_dir(key) / pipeline.slugify(season["title"])
        series.save(folder, {k: v for k, v in season.items() if k != "source_text"})
        if key == "lantern":
            (folder / "source.txt").write_text(te.ARTICLE, encoding="utf-8")
    try:
        yield d
    finally:
        series.seasons_dir, pipeline.gemini = orig
        episode._problems.cache_clear()
        runner.SEASON_WORK.clear()
        runner.SEASON_ERROR.clear()


def season_folder(key: str) -> Path:
    import series
    return series.seasons_dir(key) / ("survive-the-mothman" if key == "lantern" else "prank-war-the-thermostat")


def episode_job(key: str = "lantern", status: str = "rendered", voiced: bool = True, n: int = 3) -> Path:
    """Ep. n (3) of the channel's stub season: test_episode's good script, and (voiced) 4 s of voice a line, so the
    chapters have real times and the episode runs short of 8 minutes (Length fails)."""
    import episode, test_episode as te, wave
    lantern = key == "lantern"
    job = new_job(f"{'Survive the Mothman' if lantern else 'Prank War: The Thermostat'} Ep. {n}", channel=key)
    (job / "episode.json").write_text(json.dumps({"season": season_folder(key).name, "n": n}), encoding="utf-8")
    ep = episode.parse_episode(te.raw(lantern), "shorts" if lantern else "skit", te.LANTERN if lantern else te.SKITS)
    (job / episode.SCRIPT).write_text(json.dumps(ep), encoding="utf-8")
    if voiced:
        (job / "lines").mkdir()
        for i in range(1, len(ep["lines"]) + 1):
            with wave.open(str(job / "lines" / f"{i:02d}.wav"), "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(100)
                w.writeframes(b"\0\0" * 400)
    set_status(job, status)
    return job


def test_series_panel_states():
    with dashboard() as (call, started, port), skits_folder(), seasons() as d:
        import series, shutil
        shutil.rmtree(season_folder("lantern"))
        home = call("GET", "/")[1].decode()  # no season: New season
        assert 'id="series"' in home and 'action="/series/propose"' in home and ">New season</button>" in home
        assert 'action="/series/next"' not in home and 'http-equiv="refresh"' not in home
        assert home.index('id="h-niche"') < home.index('id="series"') < home.index('id="topics"')  # after the niche
        picks = [{"title": f"Survive the <b>{n}</b>", "premise": f"You live legend {n}.", "source": n}
                 for n in ("Mothman", "Bell Witch", "Jersey Devil")]
        runner.premises_path("lantern").write_text(json.dumps(picks), encoding="utf-8")
        home = call("GET", "/")[1].decode()  # Gemini's 3 ideas, each its own pick
        assert home.count('action="/series/new"') == 3 and "Survive the &lt;b&gt;Bell Witch&lt;/b&gt;" in home
        assert all(f'name="pick" value="{i}"' in home for i in range(3)) and "You live legend Jersey Devil." in home
        assert ">Other ideas</button>" in home
        runner.SEASON_WORK["lantern"] = ""  # New season pressed: Gemini thinks of ideas, the page follows by itself
        home = call("GET", "/")[1].decode()
        assert "Asking Gemini" in home and 'http-equiv="refresh" content="3"' in home and "/series/new" not in home
        runner.SEASON_WORK["lantern"] = "Survive the Bell Witch"  # a pick: Gemini writes its season
        home = call("GET", "/")[1].decode()
        assert "Writing the season…" in home and "Survive the Bell Witch" in home and "/series/new" not in home
        assert 'http-equiv="refresh"' not in call("GET", "/", Cookie=SKITS)[1].decode()  # the other channel's isn't
        runner.SEASON_WORK.clear()
        runner.SEASON_ERROR["lantern"] = "Couldn't write the season “Survive the Bell Witch”: boom"
        home = call("GET", "/")[1].decode()  # said once, with the picks still there to try again
        assert '<p class="alert after">Couldn&#x27;t write the season' in home
        assert home.count('action="/series/new"') == 3
        assert "boom" not in call("GET", "/")[1].decode()
        import test_episode as te
        series.save(season_folder("lantern"), {k: v for k, v in te.lantern_season().items() if k != "source_text"})
        home = call("GET", "/")[1].decode()  # a season being made: where it is, the story so far, the next episode
        assert "<h3>Survive the Mothman</h3>" in home and "Ep. 2 of 6 · Day 5-11" in home
        assert "You search the TNT area with Mary Hyre&#x27;s notes. Something follows you home." in home
        assert 'action="/series/next"' in home and ">Make next episode</button>" in home
        assert "/series/new" not in home and "/series/propose" not in home  # its ideas wait for the next season
        skits = call("GET", "/", Cookie=SKITS)[1].decode()  # Roommate Wars: its own season
        assert "Prank War: The Thermostat" in skits and "Ep. 2 of 7 · Day 6-11" in skits
        assert "Survive the Mothman" not in skits and "Mary Hyre" not in skits
        assert "Prank War: The Thermostat" not in home
        (season_folder("skits") / "season.json").write_text("{broken", encoding="utf-8")
        skits = call("GET", "/", Cookie=SKITS)[1].decode()  # a broken season file never takes home down
        assert "Can't read this channel's seasons: Expecting" in skits and 'id="topics"' in skits
        (season_folder("skits") / "season.json").write_text('{"episodes": "none", "episodes_planned": 7}',
                                                             encoding="utf-8")
        resp, skits = call("GET", "/", Cookie=SKITS)  # the right JSON, the wrong shape: still no 500
        assert resp.status == 200 and "Can't read this channel's seasons" in skits.decode()
        (season_folder("skits") / "season.json").unlink()
        runner.premises_path("skits").write_text('["just a string"]', encoding="utf-8")
        resp, skits = call("GET", "/", Cookie=SKITS)
        assert resp.status == 200 and "Can't read this channel's seasons" in skits.decode()
        (season_folder("skits") / "season.json").write_text("{broken", encoding="utf-8")
        runner.premises_path("skits").write_text(json.dumps(picks), encoding="utf-8")
        for path, form in (("/series/propose", {"version": web.fingerprint(json.dumps(picks))}),
                           ("/series/new", {"version": web.fingerprint(json.dumps(picks)), "pick": "0"})):
            resp, _ = call("POST", path, form, Cookie=SKITS)  # nor do its routes: they do nothing
            assert resp.status == 303 and not runner.SEASON_WORK, path
        resp, body = call("POST", "/series/next", {"version": "x"}, Cookie=SKITS)
        assert resp.status == 409 and "Expecting" in body.decode() and not started


def test_new_season_in_the_background():
    import series, shutil
    picks = [{"title": f"Survive the {n}", "premise": f"You live the {n}.", "source": n}
             for n in ("Mothman", "Bell Witch", "Jersey Devil")]
    orig = (series.propose, series.create)
    try:
        with dashboard() as (call, started, port), skits_folder(), seasons():
            shutil.rmtree(season_folder("lantern"))
            home = call("GET", "/")[1]
            resp, _ = call("POST", "/series/propose", {"version": version(home, "series")})
            assert resp.status == 303 and started == [(runner.propose_seasons, "lantern")]
            resp, _ = call("POST", "/series/propose", {"version": version(home, "series")})  # a double press: one ask
            assert resp.status == 303 and len(started) == 1
            runner.SEASON_WORK.clear()
            for error in (RuntimeError("Gemini HTTP 500: b'" + "{\n  \"error\": ..." * 60 + "'"),
                          json.JSONDecodeError("Expecting value", "", 0)):
                def fail(key, n=3, error=error):
                    raise error
                series.propose = fail
                runner.SEASON_WORK["lantern"] = ""
                runner.propose_seasons("lantern")  # what the press started, failing: never a 500
                assert len(runner.SEASON_ERROR["lantern"]) <= 160 and "\n" not in runner.SEASON_ERROR["lantern"]
                resp, home = call("GET", "/")
                home = home.decode()
                assert resp.status == 200 and "Couldn&#x27;t get season ideas" in home and str(error)[:10] in home
                assert ">New season</button>" in home and not runner.SEASON_WORK  # offered again
            series.propose = lambda key, n=3: picks
            runner.SEASON_WORK["lantern"] = ""
            runner.propose_seasons("lantern")
            assert json.loads(runner.premises_path("lantern").read_text(encoding="utf-8")) == picks
            home = call("GET", "/")[1]
            for stale in ({"version": "old", "pick": "1"}, {"version": version(home, "series"), "pick": "3"},
                          {"version": version(home, "series"), "pick": "x"}):
                call("POST", "/series/new", stale)  # a page the ideas moved past, or no such pick
            assert len(started) == 1
            resp, _ = call("POST", "/series/new", {"version": version(home, "series"), "pick": "1"})
            assert resp.status == 303 and started[1:] == [(runner.create_season, "lantern", picks[1])]
            assert "Writing the season…" in call("GET", "/")[1].decode()
            for pick in ("1", "2"):  # a double press, or another pick meanwhile: one season
                call("POST", "/series/new", {"version": version(home, "series"), "pick": pick})
            assert len(started) == 2
            runner.SEASON_WORK.clear()
            def fail(key, pick):
                raise ValueError("no Wikipedia article to follow for 'Bell Witch'")
            series.create = fail
            runner.SEASON_WORK["lantern"] = "Survive the Bell Witch"
            runner.create_season("lantern", picks[1])  # failing in the background: a note, and the picks again
            home = call("GET", "/")[1].decode()
            assert "Couldn&#x27;t write the season “Survive the Bell Witch”: no Wikipedia article" in home
            assert home.count('action="/series/new"') == 3 and not runner.SEASON_WORK
            def create(key, pick):
                folder = series.seasons_dir(key) / pipeline.slugify(pick["title"])
                series.save(folder, {**json.loads((season_folder("skits") / "season.json").read_text(
                    encoding="utf-8")), "title": pick["title"], "episodes": []})
                return folder
            series.create = create
            runner.create_season("lantern", picks[1])
            home = call("GET", "/")[1]
            assert not runner.premises_path("lantern").exists()  # used up: the next season asks again
            assert "<h3>Survive the Bell Witch</h3>" in home.decode() and "Ep. 0 of 7" in home.decode()
            for stale in (version(home, "series"), web.fingerprint("")):  # a season is being made: no new one
                call("POST", "/series/propose", {"version": stale})
            assert len(started) == 2
            shutil.rmtree(season_folder("skits"))
            call("POST", "/series/propose", {"version": web.fingerprint("")}, Cookie=SKITS)  # each channel its own
            assert started[2:] == [(runner.propose_seasons, "skits")]
    finally:
        series.propose, series.create = orig


def test_series_next_refuses():
    # Review Focus 2: Make next episode makes one job a press, never two, and none past the season's end.
    import series
    with dashboard() as (call, started, port), seasons():
        home = call("GET", "/")[1]
        resp, _ = call("POST", "/series/next", {"version": version(home, "series")})
        [job] = runner.jobs()
        assert resp.status == 303 and resp.getheader("Location") == f"/?started={job.name}"  # Start now's flight
        assert json.loads((job / "episode.json").read_text(encoding="utf-8")) == {"season": "survive-the-mothman",
                                                                                  "n": 3}
        assert started == [(runner.advance, job)]
        assert f"#j-{job.name} {{ view-transition-name: started;" in call("GET", f"/?started={job.name}")[1].decode()
        # a double press, or any press while Ep. 3 is unfinished
        runner.SUGGESTING.set()  # Gemini suggesting meanwhile: still no auto-refresh, which would GET /series/next
        try:
            resp, body = call("POST", "/series/next", {"version": version(home, "series")})
        finally:
            runner.SUGGESTING.clear()
        assert resp.status == 409 and len(runner.jobs()) == 1 and len(started) == 1
        assert "Survive the Mothman Ep. 3 is still being made" in body.decode()
        assert 'http-equiv="refresh"' not in body.decode()
        set_status(job, "rendered")
        resp, _ = call("POST", "/series/next", {"version": "another season"})  # a page from another season
        assert resp.status == 409 and len(runner.jobs()) == 1
        season = series.load(season_folder("lantern"))
        series.save(season_folder("lantern"), {**season, "episodes": [  # all 6 made: finished
            {**season["episodes"][0], "n": n} for n in range(1, 7)]})
        resp, body = call("POST", "/series/next", {"version": version(home, "series")})
        assert resp.status == 409 and len(runner.jobs()) == 1 and len(started) == 1
        assert ">New season</button>" in body.decode() and "No season to continue" in body.decode()


def test_rejected_episode_leaves_the_story():
    # A rejected episode is out of its season's story, so Make next episode makes that number again.
    import series
    with dashboard() as (call, started, port), seasons():
        job = episode_job()
        series.record(season_folder("lantern"), 3, job, "Day 12-16", "You follow the lights.")
        shorts = []
        for status in ("rendered", "script_ok", "done"):  # its Shorts: waiting, being made, posted
            short = new_job(f"Short {status}")
            (short / "from_episode.json").write_text(json.dumps({"season": "survive-the-mothman", "n": 3,
                                                                 "episode_job": job.name}), encoding="utf-8")
            set_status(short, status)
            shorts.append(short)
        call("POST", f"/job/{job.name}/reject", {})
        assert get_status(job) == "rejected"
        assert [get_status(s) for s in shorts] == ["rejected", "rejected", "done"]  # the posted one stays posted
        for short in shorts:  # out of the way of the episodes counted below
            shutil.rmtree(short)
        assert [e["n"] for e in series.load(season_folder("lantern"))["episodes"]] == [1, 2]
        home = call("GET", "/")[1]
        assert "Ep. 2 of 6 · Day 5-11" in home.decode()
        call("POST", "/series/next", {"version": version(home, "series")})
        [again] = [j for j in runner.jobs() if j != job]
        assert json.loads((again / "episode.json").read_text(encoding="utf-8"))["n"] == 3
        # Ep. 3 is made while Ep. 2 waits unposted; rejecting Ep. 2 leaves [1, 3]: the next press makes Ep. 2 again,
        # never a second Ep. 3 whose record would replace the real one.
        set_status(again, "rendered")
        series.record(season_folder("lantern"), 3, again, "Day 12-16", "You follow the lights.")
        two = episode_job(n=2)
        series.record(season_folder("lantern"), 2, two, "Day 5-11", "Something follows you home.")
        call("POST", f"/job/{two.name}/reject", {})
        assert [e["n"] for e in series.load(season_folder("lantern"))["episodes"]] == [1, 3]
        home = call("GET", "/")[1]
        resp, _ = call("POST", "/series/next", {"version": version(home, "series")})
        [remade] = [j for j in runner.jobs() if j not in (job, again, two)]
        assert resp.status == 303 and json.loads((remade / "episode.json").read_text(encoding="utf-8"))["n"] == 2
        set_status(remade, "rendered")  # made, not yet recorded (its record is a moment away): it holds Ep. 2
        call("POST", "/series/next", {"version": version(home, "series")})
        [four] = [j for j in runner.jobs() if j not in (job, again, two, remade)]
        assert json.loads((four / "episode.json").read_text(encoding="utf-8"))["n"] == 4


def test_episode_refuses_short_actions():
    # An episode's page offers Reject, Mark posted, Upload and Fix all; a Short's script, scene or post action posted to
    # it (a stale form, a crafted request) does nothing, where it would break the episode.
    with dashboard() as (call, started, port), seasons():
        drafted, made = episode_job(status="drafted", voiced=False), episode_job(n=4)
        for job, action, form in ((drafted, "approve_script", {"script": "A Short's script."}),
                                  (drafted, "save_script", {"script": "A Short's script."}),
                                  (made, "revise_script", {"script": "A Short's script."}),
                                  (made, "save_post", {"title": "New title"}), (made, "regen", {"n": "1"}),
                                  (made, "rerender", {}), (made, "restyle", {"palette": "red"}),
                                  (made, "describe", {}), (made, "thumbnail", {"scene": "1"})):
            resp, _ = call("POST", f"/job/{job.name}/{action}", form)
            assert resp.status == 303 and not (job / "script.txt").exists() and not (job / "scenes.json").exists()
        assert started == [] and get_status(drafted) == "drafted" and get_status(made) == "rendered"
        call("POST", f"/job/{made.name}/rework", {})  # Fix all still works
        assert started == [(runner.rework_episode, made)]


def test_episode_job_page():
    import episode, episode_video
    with dashboard() as (call, started, port), skits_folder() as sk, seasons():
        job = episode_job()
        (job / "video.mp4").write_bytes(b"v")
        (job / "thumbnail.jpg").write_bytes(b"jpg")
        short = new_job("Survive the Mothman Ep. 3: A shape with red eyes")
        (short / "from_episode.json").write_text(json.dumps({"season": "survive-the-mothman", "n": 3,
                                                             "episode_job": job.name}), encoding="utf-8")
        set_status(short, "script_ok")
        token, orig = Path(tempfile.mkdtemp()) / "youtube_token.json", web.p.YOUTUBE_TOKEN
        token.write_text("{}", encoding="utf-8")
        web.p.YOUTUBE_TOKEN = token
        holds, asked = pipeline.gemini, []  # seasons(): every fact holds

        def refuse(prompt, json_mode=False, images=()):  # a page request never asks Gemini (it can wait 80 s)
            asked.append(prompt)
            raise RuntimeError("Gemini unavailable")
        try:
            ep = json.loads((job / episode.SCRIPT).read_text(encoding="utf-8"))
            wavs = sorted((job / "lines").glob("*.wav"))
            results = episode.episode_checks(ep, episode.load_season(season_folder("lantern")), 3,
                                             [e - s for s, e in episode_video.timings(wavs, ep)])
            assert [ok for ok, _ in results] == [True] * 3 + [False] + [True] * 7  # 7:28: too short
            pipeline.gemini = refuse
            resp, page = call("GET", f"/job/{job.name}")
            page = page.decode()
            assert resp.status == 200 and "Can't show this step" not in page and "Episode · " in page and not asked
            assert f'src="/files/{job.name}/video.mp4"' in page and f'src="/files/{job.name}/thumbnail.jpg' in page
            marks = episode_video.chapter_marks(ep, episode_video.timings(wavs, ep))
            assert marks[0] == (0, "Day 12: Night 1") and len(marks) == 5  # the 8 s cold open merges into it
            for t, name in marks:  # the chapters with their times
                assert f'<span class="t">{int(t) // 60:02d}:{int(t) % 60:02d}</span>{name}</li>' in page, name
            assert '<span class="t">01:35</span>Day 13: Night 2</li>' in page
            for ok, msg in results[:-1]:
                assert web.esc(msg) in page, msg
            assert "Facts: not checked yet" in page  # no saved verdict yet
            assert f'<li class=fix>{web.esc(results[3][1])}<form method="post" action="/job/{job.name}/rework">' in page
            assert page.count(">Fix all</button>") == 1
            rework, voice = episode.rework_episode, os.environ.get("VOICE_FILE")
            fixes = []
            episode.rework_episode = lambda ep, season, n, cast, kind, failed: fixes.append(failed) or ep
            pipeline.gemini, os.environ["VOICE_FILE"] = holds, "narrator.wav"
            try:  # what Fix all starts: judged on the voices' real lengths, as the page shows it
                runner.rework_episode(job)
            finally:
                episode.rework_episode, pipeline.gemini = rework, refuse
                os.environ.pop("VOICE_FILE") if voice is None else os.environ.__setitem__("VOICE_FILE", voice)
            assert fixes == [[results[3][1]]] and results[3][1].startswith("Length: 7:28")
            assert "stays as it was" in runner.read_note(job)  # the same lines are no better, judged alike
            assert json.loads((job / runner.FACTS).read_text(encoding="utf-8")) == list(results[-1])
            runner.note(job, "")
            page = call("GET", f"/job/{job.name}")[1].decode()  # the saved verdict, Gemini still never asked
            assert "Facts: what it names matches the article “Mothman”" in page and not asked
            assert f'href="/job/{short.name}"' in page and "Shorts from this episode" in page  # its Shorts
            assert f'action="/job/{job.name}/youtube"' in page and "Mark posted" in page  # post it
            assert 'value="Survive the Mothman Ep. 3: Day 12-16 | The lights over the bunkers"' in page
            assert "Chapters:\n00:00 Day 12: Night 1\n01:35 Day 13: Night 2" in page
            assert "Would you open the door?</textarea>" in page
            assert "End screen" not in page
            call("POST", f"/job/{job.name}/rework", {})  # Fix all: the episode's own rework, in the background
            assert started == [(runner.rework_episode, job)]
            (job / "youtube.txt").write_text("https://youtube.com/watch?v=abc", encoding="utf-8")
            page = call("GET", f"/job/{job.name}")[1].decode()  # up, its playlist add still to retry
            assert "End screen: in Studio, Editor → End screen → Import from video" in page
            assert f'action="/job/{job.name}/youtube"' in page and ">Fix all</button>" not in page
            (job / "playlist.txt").write_text("PL1", encoding="utf-8")
            set_status(job, "done")
            page = call("GET", f"/job/{job.name}")[1].decode()
            assert "End screen: in Studio, Editor → End screen → Import from video" in page
            assert f'action="/job/{job.name}/youtube"' not in page and 'href="https://youtube.com/watch?v=abc"' in page
            set_status(job, "rejected")
            page = call("GET", f"/job/{job.name}")[1].decode()  # rejected: its video, nothing to post
            assert f'src="/files/{job.name}/video.mp4"' in page and "Ready to post" not in page
            set_status(job, "rendered")
            home = call("GET", "/")[1].decode()  # its card: the 16:9 thumbnail, and what it is
            assert f'<img class="thumb wide" src="/files/{job.name}/thumbnail.jpg' in home
            assert "Episode · " in home and "Short · Ep. 3 · " in home
            runner.BUSY.add(job.name)
            try:  # while it is made: progress and Cancel, no checks
                page = call("GET", f"/job/{job.name}")[1].decode()
                assert f'action="/job/{job.name}/cancel"' in page and "Episode check" not in page
            finally:
                runner.BUSY.discard(job.name)
            drafted = episode_job(status="drafted", voiced=False)
            (drafted / episode.SCRIPT).unlink()  # Gemini hasn't written it yet: stalled, Retry
            page = call("GET", f"/job/{drafted.name}")[1].decode()
            assert "Can't show this step" not in page and f'action="/job/{drafted.name}/retry"' in page
            rw = episode_job("skits")  # Roommate Wars: an episode's page, not a skit's
            (rw / "video.mp4").write_bytes(b"v")
            page = call("GET", f"/job/{rw.name}")[1].decode()
            assert "Can't show this step" not in page and "Episode check" in page and "Skit check" not in page
            assert "Prank War: The Thermostat Ep. 3: Day 12-16" in page and "Facts" not in page
            call("POST", f"/job/{rw.name}/rework_skit", {})  # never a skit's rework
            call("POST", f"/job/{rw.name}/rework", {})
            assert started[1:] == [(runner.rework_episode, rw)]
            for path in ("/", "/settings", "/archive", f"/job/{short.name}"):  # every page still renders
                assert call("GET", path)[0].status == 200, path
            assert not asked
        finally:
            web.p.YOUTUBE_TOKEN = orig


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
