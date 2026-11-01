import contextlib, io, json, os, tempfile, threading, time
os.environ["KIT_DIR"] = tempfile.mkdtemp()  # phone copies made by these tests never reach the real OneDrive
from datetime import date, datetime
from pathlib import Path

import pipeline
import runner
from pipeline import QuotaError, get_status, new_job, set_status

pipeline.searched_phrases = lambda name: []  # YouTube's autocomplete is the internet: off in every test here


def _offline(prompt, json_mode=False, images=()):
    raise RuntimeError("no Gemini in these tests")


pipeline.gemini = _offline  # a finished video's pinned comment never reaches the real Gemini; a test that needs one stubs it

GOOD = {"title": "T", "hashtags": ["a", "b"],
        "scenes": [{"narration": f"n{i}", "image_prompt": f"p{i}"} for i in range(6)]}


def tmp_job(status):
    job = Path(tempfile.mkdtemp())
    set_status(job, status)
    return job


def test_phone_kit_in_onedrive():
    home, jobs_dir = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
    orig = (pipeline.JOBS, os.environ.get("KIT_DIR"), os.environ.get("OneDrive"))
    pipeline.JOBS = jobs_dir
    os.environ.pop("KIT_DIR", None)
    os.environ["OneDrive"] = str(home)  # the default: a "Shorts Studio" folder in OneDrive
    try:
        assert runner.kit_dir() == home / "Shorts Studio"
        job = new_job("Mothman")
        set_status(job, "rendered")
        (job / "scenes.json").write_text(json.dumps({**GOOD, "title": "Mothman: 1966", "caption": "Cap."}))
        (job / "video.mp4").write_bytes(b"video")
        (job / "thumbnail.jpg").write_bytes(b"jpg")
        drafting = new_job("Not done")
        runner.export_kits()  # every finished job, e.g. at startup
        folder = home / "Shorts Studio" / job.name
        assert sorted(f.name for f in folder.iterdir()) == ["post.txt", "thumbnail.jpg", "video.mp4"]
        post = (folder / "post.txt").read_text(encoding="utf-8")
        assert post.startswith("Mothman: 1966 #shorts #viralshorts #a #b\n\nCap.\n\n#a #b") and "Made for kids = No" in post
        assert not (home / "Shorts Studio" / drafting.name).exists()
        (job / "video.mp4").write_bytes(b"re-rendered")  # a newer video replaces the copy; text is rewritten
        os.utime(job / "video.mp4", (time.time() + 60, time.time() + 60))
        (job / "scenes.json").write_text(json.dumps({**GOOD, "title": "Mothman: the bridge", "caption": "Cap."}))
        runner.export_kit(job)
        assert (folder / "video.mp4").read_bytes() == b"re-rendered"
        assert (folder / "post.txt").read_text(encoding="utf-8").startswith("Mothman: the bridge")
        os.environ["KIT_DIR"] = "off"
        assert runner.kit_dir() is None
        runner.export_kit(new_job("Elsewhere"))  # no folder, no copy, no error
    finally:
        pipeline.JOBS = orig[0]
        for key, value in zip(("KIT_DIR", "OneDrive"), orig[1:]):
            os.environ.pop(key, None) if value is None else os.environ.__setitem__(key, value)


def test_redo_all_images_keeps_the_video_until_done():
    job, calls, asked = tmp_job("rendered"), [], []
    (job / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
    def redraw(path, only=None, on_image=None):
        asked.append(only)
        on_image(1, len(only), 1)
    restore = stub_story(calls, gen_images=redraw)
    try:
        runner.restyle_images(job)
    finally:
        restore()
    assert asked == [set(range(1, 7))]  # every scene, each replaced only as its new image arrives
    assert calls == ["render", "thumbnail"] and get_status(job) == "rendered" and not runner.read_note(job)
    def quota(path, only=None, on_image=None):
        raise QuotaError("Cloudflare Workers AI free allocation used up")
    other, calls = tmp_job("rendered"), []
    (other / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
    restore = stub_story(calls, gen_images=quota)
    try:
        runner.restyle_images(other)
    finally:
        restore()
    # The limit hit: the finished video stays as it was, postable, with a note saying when to try again.
    assert calls == [] and get_status(other) == "rendered" and "kept the video" in runner.read_note(other)


def test_drawing_turns_go_to_the_highest_score():
    # Waiting videos get the graphics card best viral score first, never in a polling race.
    jobs, order = [], []
    for score in (70, 90, 80):
        job = tmp_job("script_ok")
        (job / "viral.txt").write_text(str(score), encoding="utf-8")
        jobs.append(job)
    runner._drawing.acquire()  # another video is drawing
    def wait(job):
        runner._wait_to_draw(job, lambda text: None)
        order.append(pipeline.viral(job))
        runner._drawing.release()
    threads = [threading.Thread(target=wait, args=(j,)) for j in jobs]
    for t in threads:
        t.start()
        time.sleep(0.1)  # 70 arrives first: arrival must not beat score
    time.sleep(0.5)
    runner._drawing.release()
    for t in threads:
        t.join(15)
    assert order == [90, 80, 70] and not runner._waiting


def test_rewrite_description():
    job, orig = tmp_job("rendered"), runner.p.write_description
    runner.p.write_description = lambda j: None
    try:
        runner.describe_post(job)
        assert "Description rewritten" in " | ".join(runner.read_log(job)) and not runner.read_note(job)
        def down(j):
            raise QuotaError("Gemini free-tier quota hit")
        runner.p.write_description = down
        runner.describe_post(job)
        assert "Couldn't rewrite the description: Gemini free-tier quota hit" in runner.read_note(job)
        assert get_status(job) == "rendered"
    finally:
        runner.p.write_description = orig


def test_rework():
    # Fix all: one pass for every failing check. Title and description are fixed in place; a failing script check
    # makes the video again from the new script (which remakes title and description too), but only once Gemini has
    # written it, so a failure leaves the finished video as it was.
    job, made = tmp_job("rendered"), []
    (job / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
    (job / "script.txt").write_text("Old words.", encoding="utf-8")
    (job / "video.mp4").write_bytes(b"v")
    orig = (runner.p.rework_title, runner.p.rework_script, runner.p.write_description, runner.p.viral_checks,
            runner.advance)
    def down(j):
        raise QuotaError("Gemini free-tier quota hit")
    def failing(*parts):  # every check of these parts fails
        runner.p.viral_checks = lambda j: [(part not in parts, "") for part in runner.p.CHECK_PARTS]
    runner.p.rework_title, runner.p.rework_script = lambda j: made.append("title"), down
    runner.p.write_description = lambda j: made.append("description")
    runner.advance = lambda j: made.append(get_status(j))
    try:
        failing("title", "description")
        runner.rework(job)
        assert made == ["title", "description"] and get_status(job) == "rendered"
        failing("script", "title")
        runner.rework(job)
        assert "Couldn't fix the viral checks: Gemini free-tier quota hit" in runner.read_note(job)
        assert made == ["title", "description"] and get_status(job) == "rendered" and (job / "video.mp4").exists()
        runner.p.rework_script = lambda j: "New words."
        runner.rework(job)  # the script fix covers the title: no separate title pass
        assert made == ["title", "description", "script_ok"]
        assert (job / "script.txt").read_text(encoding="utf-8") == "New words."
        assert not any((job / f).exists() for f in ("scenes.json", "video.mp4"))
    finally:
        (runner.p.rework_title, runner.p.rework_script, runner.p.write_description, runner.p.viral_checks,
         runner.advance) = orig


def test_upload_to_youtube():
    import sys, types
    fake, calls = types.ModuleType("uploader"), []
    def ok(j, on_step=None):
        on_step("Uploading to YouTube: 50%")
        calls.append(j)
        return "https://youtube.com/shorts/abc"
    def broken(j, on_step=None):
        raise RuntimeError("YouTube sign-in expired")
    sys.modules["uploader"], fake.upload = fake, ok
    try:
        job = tmp_job("rendered")
        runner.upload_youtube(job)
        assert calls == [job] and get_status(job) == "done" and not runner.read_note(job)  # posted
        text = " | ".join(runner.read_log(job))
        assert "Uploading to YouTube: 50%" in text and "On YouTube: https://youtube.com/shorts/abc" in text
        fake.upload, other = broken, tmp_job("rendered")
        runner.upload_youtube(other)
        assert get_status(other) == "rendered" and "YouTube upload failed: YouTube sign-in expired" in runner.read_note(other)
    finally:
        del sys.modules["uploader"]


def test_allowed():
    allowed = runner.allowed
    assert allowed("approve_script", "drafted") and not allowed("approve_script", "images_ok")
    assert allowed("save_script", "drafted") and not allowed("save_script", "script_ok")
    assert allowed("approve_images", "script_ok") and not allowed("approve_images", "rendered")
    assert allowed("posted", "rendered") and not allowed("posted", "script_ok")
    assert not allowed("reject", "done") and not allowed("regen", "drafted")
    assert not allowed("bogus", "drafted")
    assert allowed("posted", "clips_ready") and allowed("reject", "clipping") and allowed("reject", "clips_ready")
    assert allowed("drop", "clips_ready") and allowed("repick", "clips_ready")
    assert not allowed("drop", "clipping") and not allowed("repick", "rendered") and not allowed("posted", "clipping")


def test_advance_runs_clip_steps():
    job, calls = tmp_job("clipping"), []
    def transcribe(j, on_step=None, cancelled=None):
        calls.append("transcribe")
        on_step("Transcribed 100% (0:40 of 0:40)")
        assert cancelled() is False
        (j / "transcript.json").write_text("{}")
    def pick(j):
        calls.append("pick")
        (j / "moments.json").write_text("{}")
        return [{}, {}]
    def cut(j, on_step=None, cancelled=None):
        calls.append("cut")
        on_step("Cutting clip 1/2…")
    orig = (runner.clips.transcribe, runner.clips.pick_moments, runner.clips.cut_clips)
    runner.clips.transcribe, runner.clips.pick_moments, runner.clips.cut_clips = transcribe, pick, cut
    try:
        runner.advance(job)
    finally:
        runner.clips.transcribe, runner.clips.pick_moments, runner.clips.cut_clips = orig
    assert calls == ["transcribe", "pick", "cut"] and get_status(job) == "clips_ready", runner.read_note(job)
    text = " | ".join(runner.read_log(job))
    for part in ("Transcribing", "Transcribed 100%", "2 moments picked", "Cutting clip 1/2", "Clips ready"):
        assert part in text, (part, text)
    assert runner.stalled(tmp_job("clipping")) and not runner.stalled(job)


def test_advance_skips_busy_job():
    job = tmp_job("drafted")  # no topic.txt: if the guard fails, advance errors instead of calling Gemini
    runner.note(job, "old")
    runner.BUSY.add(job.name)
    try:
        runner.advance(job)
    finally:
        runner.BUSY.discard(job.name)
    assert not (job / "script.txt").exists() and runner.read_note(job) == "old"
    set_status(job, "rendered")
    runner.advance(job)  # waits for a human to post it: no network
    assert not runner.is_busy(job) and runner.read_note(job) == ""
    broken = tmp_job("drafted")
    runner.advance(broken)  # missing topic.txt
    assert runner.read_note(broken).startswith("Failed:") and not runner.is_busy(broken)


def test_reject_during_render_wins():
    rejected, ok = tmp_job("images_ok"), tmp_job("images_ok")
    orig = runner.p.render
    try:
        runner.p.render = lambda j, **kw: set_status(j, "rejected")  # user rejects mid-render
        runner.advance(rejected)
        runner.p.render = lambda j, **kw: None
        runner.advance(ok)
    finally:
        runner.p.render = orig
    assert get_status(rejected) == "rejected" and get_status(ok) == "rendered"
    assert not runner.is_busy(rejected) and not runner.is_busy(ok)


def test_cancel_stops_at_next_step():
    job = tmp_job("images_ok")
    def render(j, on_step=None, cancelled=None):
        on_step("one")
        assert runner.cancel(j) and cancelled()
        on_step("two")
        raise AssertionError("not stopped")
    orig, runner.p.render = runner.p.render, render
    try:
        runner.advance(job)
    finally:
        runner.p.render = orig
    text = " | ".join(runner.read_log(job))
    assert "one" in text and "two" not in text and "Cancelled" in text
    assert get_status(job) == "images_ok" and runner.read_note(job) == runner.CANCELLED_NOTE
    assert not runner.is_busy(job) and not runner.cancelled(job)
    assert not runner.cancel(job)  # idle: nothing to cancel, and no flag left to cancel the next run


def test_reject_mid_step_leaves_no_note():
    job = tmp_job("images_ok")
    def render(j, on_step=None, cancelled=None):
        set_status(j, "rejected")
        runner.cancel(j)
        on_step("x")
    orig, runner.p.render = runner.p.render, render
    try:
        runner.advance(job)
    finally:
        runner.p.render = orig
    assert get_status(job) == "rejected" and runner.read_note(job) == "" and not runner.cancelled(job)


def test_cancel_after_last_image_stops_before_render():
    # The images are kept, the render doesn't start, and the note keeps resume_all from rendering it later.
    job = tmp_job("script_ok")
    (job / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
    (job / "scenes").mkdir()
    for n in range(1, 6):
        (job / "scenes" / f"{n:02d}.png").write_bytes(b"png")
    def last_image(path, only=None, on_image=None):
        (job / "scenes" / "06.png").write_bytes(b"png")
        runner.cancel(job)
        on_image(1, 1, 6)
    orig = (runner.gen_images, runner.p.render)
    runner.gen_images, runner.p.render = last_image, lambda j, **kw: 1 / 0
    try:
        runner.advance(job)
    finally:
        runner.gen_images, runner.p.render = orig
    assert pipeline.next_action(job) == "await_images" and runner.read_note(job) == runner.CANCELLED_NOTE
    assert "Cancelled" in " | ".join(runner.read_log(job))


def test_narration_runs_while_images_generate():
    # TTS takes ~45 s of CPU: it starts in the background once scenes exist, so the render doesn't wait for it. A failure there is only logged: the render narrates again.
    job = tmp_job("script_ok")
    (job / "script.txt").write_text("s", encoding="utf-8")
    narrating, imaging, threads = threading.Event(), threading.Event(), []
    def narrate(j):
        narrating.set()
        if imaging.wait(2):  # only true when narration doesn't block the images
            raise RuntimeError("no voice file")
    def images(path, only=None, on_image=None):
        imaging.set()
        assert narrating.wait(2), "narration didn't start"
        (job / "scenes").mkdir()
        for n in range(1, 7):
            (job / "scenes" / f"{n:02d}.png").write_bytes(b"png")
    def start(fn, *args):
        threads.append(threading.Thread(target=fn, args=args))
        threads[-1].start()
    orig = (runner.p.split_scenes, runner.p.narrate, runner.gen_images, runner.start, runner.p.render)
    runner.p.split_scenes, runner.p.narrate, runner.gen_images, runner.start = (
        lambda s, source="", searched=(): GOOD), narrate, images, start
    runner.p.render = lambda j, **kw: None
    try:
        runner.advance(job)
        for t in threads: t.join(5)
        runner.p.narrate = lambda j: (j / "scenes.json").read_text()
        runner._narrate_early(job / "deleted")  # a deleted job folder: nothing to log to, and no crash
    finally:
        runner.p.split_scenes, runner.p.narrate, runner.gen_images, runner.start, runner.p.render = orig
    assert get_status(job) == "rendered" and runner.read_note(job) == "", runner.read_note(job)
    assert "Narration failed: no voice file" in " | ".join(runner.read_log(job)), runner.read_log(job)


def test_delete_job():
    orig = pipeline.JOBS
    try:
        pipeline.JOBS = Path(tempfile.mkdtemp())
        done, active, busy, locked = new_job("d"), new_job("a"), new_job("b"), new_job("l")
        for j in (done, busy, locked):
            set_status(j, "rejected")
        (done / "video.mp4").write_bytes(b"v")
        runner.delete(done)
        runner.delete(active)  # still in progress: Reject it first
        runner.BUSY.add(busy.name)
        try:
            runner.delete(busy)
        finally:
            runner._release(busy)
        with open(locked / "topic.txt", encoding="utf-8"):  # e.g. a video still streaming to the browser
            runner.delete(locked)
        assert not done.exists() and active.exists() and busy.exists() and (locked / "topic.txt").exists()
        assert runner.read_note(locked).startswith("Couldn't delete") and not runner.is_busy(locked)
        (pipeline.JOBS / ".deleted-x").mkdir()  # leftovers of a delete that couldn't finish
        (pipeline.JOBS / ".deleted-x" / "status").write_text("rejected")
        assert runner.jobs() == [active, busy, locked]
    finally:
        pipeline.JOBS = orig


def test_resume_all_skips_cancelled():
    orig, started = (pipeline.JOBS, runner.start), []
    try:
        pipeline.JOBS = Path(tempfile.mkdtemp())
        stopped, failed = new_job("c"), new_job("f")  # drafted with no script: both stalled
        runner.note(stopped, runner.CANCELLED_NOTE)
        runner.note(failed, "Failed: boom")
        # left waiting for an approval from before approvals went automatic: they go on to the video
        script, images, held, video = new_job("s"), new_job("i"), new_job("h"), new_job("v")
        (script / "script.txt").write_text("s", encoding="utf-8")
        for j in (images, held):
            set_status(j, "script_ok")
            (j / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
            (j / "scenes").mkdir()
            for n in range(1, 7):
                (j / "scenes" / f"{n:02d}.png").write_bytes(b"png")
        runner.note(held, runner.CANCELLED_NOTE)
        set_status(video, "rendered")  # waits for a human to post it
        runner.start = lambda fn, job: started.append(job) if fn is runner.advance else None
        runner.resume_all()
    finally:
        pipeline.JOBS, runner.start = orig
    assert sorted(started) == sorted([failed, script, images])


def test_resume_all_goes_best_score_first():
    # After a restart the unfinished videos finish best viral score first, not in folder-name order.
    orig, started = (pipeline.JOBS, runner.start), []
    try:
        pipeline.JOBS = Path(tempfile.mkdtemp())
        for topic in ("Alpha [70% viral]", "Beta", "Gamma [90% viral]", "Delta [85% viral]"):
            new_job(topic)
        runner.start = lambda fn, job: started.append(pipeline.viral(job)) if fn is runner.advance else None
        runner.resume_all()
    finally:
        pipeline.JOBS, runner.start = orig
    # Each in its own thread, so one renders while the next draws; started in score order for the drawing gate.
    assert started == [90, 85, 70, None]


def test_regen_notes_quota():
    job = tmp_job("script_ok")
    def boom(*a, **k): raise QuotaError("Cloudflare Workers AI free allocation used up")
    orig, runner.gen_images = runner.gen_images, boom
    try:
        runner.regen_scene(job, 2)
        assert "quota" in runner.read_note(job).lower() and not runner.is_busy(job)
        assert "Scene 2 stopped: Cloudflare" in runner.read_log(job)[-1]  # the activity log says how it ended
        runner.gen_images = lambda *a, **k: 1 / 0
        runner.regen_scene(job, 3)
        assert "Scene 3 failed: division by zero" in runner.read_log(job)[-1]
        runner.BUSY.add(job.name)
        runner.regen_scene(job, 2)
        assert runner.read_note(job).startswith("Busy")
    finally:
        runner.gen_images = orig
        runner.BUSY.discard(job.name)


def test_regen_new_prompt():
    job = tmp_job("script_ok")
    (job / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
    calls = []
    orig, runner.gen_images = runner.gen_images, lambda path, only=None, **kw: calls.append((path, only))
    try:
        runner.regen_scene(job, 2, "a red lighthouse")
        runner.regen_scene(job, 3, "   ")
    finally:
        runner.gen_images = orig
    scenes = pipeline._scenes(job)["scenes"]
    assert scenes[1]["image_prompt"] == "a red lighthouse" and scenes[2]["image_prompt"] == "p2"
    assert scenes[1]["shows_creature"] is False and "shows_creature" not in scenes[2]  # no creature, no description
    assert calls == [(job / "scenes.json", {2}), (job / "scenes.json", {3})]
    assert runner.read_note(job) == ""
    runner.gen_images = lambda path, only=None, **kw: calls.append(only)
    try:
        runner.regen_scene(job, 2, "The creature on the porch")
    finally:
        runner.gen_images = orig
    assert pipeline._scenes(job)["scenes"][1]["shows_creature"] is True and calls[-1] == {2}


def test_note():
    job = Path(tempfile.mkdtemp())
    assert runner.read_note(job) == ""
    runner.note(job, "a" * 1000 + "b" * 1000)
    assert runner.read_note(job) == "a" * 500 + "b" * 1000
    runner.note(job, "")
    assert not (job / "note.txt").exists() and runner.read_note(job) == ""


def test_daily_survives_bad_job():
    # Unfinished jobs resume past a broken one, and no new job starts: the week's batch is made on GitHub.
    orig = (pipeline.JOBS, runner.TOPICS, runner.advance, runner.weekly_niches)
    started = []
    try:
        pipeline.JOBS = Path(tempfile.mkdtemp())
        bad, todo = new_job("bad"), new_job("todo")  # todo: drafted with no script, so stalled
        set_status(bad, "script_ok")
        (bad / "scenes.json").write_text("{corrupt")
        runner.TOPICS = pipeline.JOBS / "topics.txt"
        runner.TOPICS.write_text("Next topic\n", encoding="utf-8")
        runner.advance = started.append
        runner.weekly_niches = lambda: started.append("niches")
        runner.daily()
        assert started == [todo, "niches"] and len(runner.jobs()) == 2  # the weekly niche check comes last
        assert runner.TOPICS.read_text(encoding="utf-8") == "Next topic\n"
    finally:
        pipeline.JOBS, runner.TOPICS, runner.advance, runner.weekly_niches = orig
    assert runner.read_note(bad).startswith("Skipped")


def test_niche_rewritten_once_a_week_and_kept_in_history():
    # Each channel's niche is rewritten once a Monday-to-Sunday week; the line it replaces goes to the history; a
    # Gemini failure leaves that niche as it was, and it is tried again the next day.
    import analytics, channels
    folder = Path(tempfile.mkdtemp())
    orig = (pipeline.JOBS, runner.NICHE, channels.CHANNELS, analytics.new_niche)
    pipeline.JOBS, runner.NICHE = folder / "jobs", folder / "niche.txt"
    channels.CHANNELS = {**channels.CHANNELS, "skits": channels.Channel("skits", "Roommate Wars", "skit", folder / "s",
                                                                       "SKITS_CHANNEL_ID")}
    runner.NICHE.write_text("US cryptids", encoding="utf-8")
    asked = []
    def new_niche(key, niche, today=None):
        asked.append((key, niche, today))
        if key == "skits":
            raise QuotaError("Gemini free-tier quota hit")
        return "US cryptids and Thanksgiving folklore"
    analytics.new_niche = new_niche
    due = runner.niche_due
    try:
        assert due("", date(2026, 11, 2)) and due("junk", date(2026, 11, 2))  # never updated
        assert due("2026-11-01", date(2026, 11, 2))  # Sunday, then Monday: a new week
        assert not due("2026-11-02", date(2026, 11, 8)) and due("2026-10-26", date(2026, 11, 2))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            runner.weekly_niches(date(2026, 11, 2))
        assert "Roommate Wars's weekly niche not updated" in out.getvalue()
        assert runner.NICHE.read_text(encoding="utf-8") == "US cryptids and Thanksgiving folklore"
        assert not (folder / "s" / "niche.txt").exists()  # the failed one: untouched
        history = [json.loads(l) for l in (pipeline.JOBS / ".niche_history.jsonl").read_text("utf-8").splitlines()]
        assert history == [{"date": "2026-11-02", "channel": "lantern", "old": "US cryptids",
                            "new": "US cryptids and Thanksgiving folklore"}]
        assert runner.niche_updated() == {"lantern": "2026-11-02"}
        with contextlib.redirect_stdout(io.StringIO()):
            runner.weekly_niches(date(2026, 11, 3))  # Lantern is done this week; skits is retried
        assert [(k, n) for k, n, _ in asked] == [("lantern", "US cryptids"), ("skits", ""), ("skits", "")]
        analytics.new_niche = lambda key, niche, today=None: "US cryptids and Thanksgiving folklore"
        runner.weekly_niches(date(2026, 11, 9))  # the next week: Lantern's line is unchanged, so only skits' is kept
        assert len((pipeline.JOBS / ".niche_history.jsonl").read_text("utf-8").splitlines()) == 2
        assert runner.niche_updated() == {"lantern": "2026-11-09", "skits": "2026-11-09"}
        assert (folder / "s" / "niche.txt").read_text(encoding="utf-8") == "US cryptids and Thanksgiving folklore"
    finally:
        pipeline.JOBS, runner.NICHE, channels.CHANNELS, analytics.new_niche = orig


def test_archive_deletes_posted_videos_after_30_days():
    orig = pipeline.JOBS
    try:
        pipeline.JOBS = Path(tempfile.mkdtemp())
        old, fresh, rejected = (new_job(t) for t in ("old", "fresh", "rejected"))
        set_status(old, "done"); set_status(fresh, "done"); set_status(rejected, "rejected")
        month = runner.ARCHIVE_DAYS * 86400
        for job in (old, rejected):
            os.utime(job / "status", (time.time() - month - 60,) * 2)
        runner.purge_archive()
        assert not old.exists() and fresh.exists() and rejected.exists()  # only posted ones, and only once old
    finally:
        pipeline.JOBS = orig


def test_pc_stays_awake_only_while_busy():
    stop, seen = threading.Event(), []
    orig = (runner.stay_awake, runner.daily, runner.SCHEDULER_INTERVAL, pipeline.JOBS)
    def awake(busy):
        seen.append(busy)
        if len(seen) == 2:
            stop.set()
        runner.BUSY.add("job") if len(seen) == 1 else None
    runner.stay_awake, runner.daily, runner.SCHEDULER_INTERVAL = awake, lambda: None, 0.01
    pipeline.JOBS = Path(tempfile.mkdtemp())
    try:
        runner.scheduler(stop)
    finally:
        runner.BUSY.discard("job")
        runner.stay_awake, runner.daily, runner.SCHEDULER_INTERVAL, pipeline.JOBS = orig
    assert seen == [False, True]  # idle: Windows may sleep; a job running: it may not
    runner.stay_awake(False)  # the real call works here too (a no-op off Windows)


def test_pop_topic():
    assert runner.TOPICS == pipeline.ROOT / "topics.txt"
    f = Path(tempfile.mkdtemp()) / "topics.txt"
    f.write_text("First [82% viral]\n\n Second \n", encoding="utf-8")
    assert runner.pop_topic(f) == "First [82% viral]"  # new_job keeps the score aside, out of the script's topic
    assert runner.pop_topic(f) == "Second"
    assert runner.pop_topic(f) is None
    assert runner.pop_topic(f.with_name("missing.txt")) is None


def test_daily_due():
    due = runner.daily_due
    assert not due(datetime(2026, 10, 23, 10, 0), "2026-10-23", "09:00")
    assert not due(datetime(2026, 10, 24, 8, 59), "2026-10-23", "09:00")
    assert due(datetime(2026, 10, 24, 9, 0), "2026-10-23", "09:00")
    assert due(datetime(2026, 10, 24, 23, 30), "", "09:00")
    assert due(datetime(2026, 10, 24, 10, 0), "", "9:00")  # unpadded hour still compares as a time


def test_parse_daily_time():
    parse = runner.parse_daily_time
    assert parse("9:00") == "09:00" and parse(" 21:30 ") == "21:30" and parse("00:00") == "00:00"
    assert parse(None) == "09:00" and parse("") == "09:00" and parse("  ") == "09:00"
    for bad in ["9am", "09:00:00", "21.30", "24:00", "09:60", "09:00 # morning", "9:0", "123:00"]:
        try:
            parse(bad)
        except ValueError as e:
            assert repr(bad) in str(e)
        else:
            raise AssertionError(f"accepted {bad!r}")


def test_scheduler_survives_bad_daily_time():
    stop, calls = threading.Event(), []
    orig = (pipeline.JOBS, runner.daily, getattr(runner, "SCHEDULER_INTERVAL", 30), os.environ.get("DAILY_TIME"))
    try:
        pipeline.JOBS = Path(tempfile.mkdtemp()) / "jobs"
        runner.daily = lambda: calls.append(1)
        runner.SCHEDULER_INTERVAL = 0.01
        os.environ["DAILY_TIME"] = "9am"
        t = threading.Thread(target=runner.scheduler, args=(stop,), daemon=True)
        with contextlib.redirect_stderr(io.StringIO()) as err:  # one traceback per pass
            t.start()
            t.join(0.2)
            alive = t.is_alive()
            stop.set()
            t.join(2)
        assert "DAILY_TIME must be HH:MM (24h), got '9am'" in err.getvalue()
    finally:
        pipeline.JOBS, runner.daily, runner.SCHEDULER_INTERVAL = orig[:3]
        if orig[3] is None: os.environ.pop("DAILY_TIME", None)
        else: os.environ["DAILY_TIME"] = orig[3]
    assert alive and not t.is_alive() and calls == []


def test_scheduler_marks_day_before_daily():
    stop, seen = threading.Event(), []
    def fake_daily():
        seen.append((pipeline.JOBS / ".last_daily").read_text(encoding="utf-8"))
        stop.set()
    orig = (pipeline.JOBS, runner.daily, os.environ.get("DAILY_TIME"))
    try:
        pipeline.JOBS = Path(tempfile.mkdtemp()) / "jobs"  # missing: scheduler creates it
        runner.daily = fake_daily
        os.environ["DAILY_TIME"] = "00:00"
        runner.scheduler(stop)
    finally:
        pipeline.JOBS, runner.daily = orig[:2]
        if orig[2] is None: os.environ.pop("DAILY_TIME", None)
        else: os.environ["DAILY_TIME"] = orig[2]
    assert seen == [f"{date.today():%Y-%m-%d}"]


def test_log_keeps_recent_lines():
    import tempfile
    job = Path(tempfile.mkdtemp())
    assert runner.read_log(job) == []
    for i in range(20):
        runner.log(job, f"step {i}")
    lines = runner.read_log(job)
    assert len(lines) == 15 and lines[-1].endswith("step 19") and lines[0].endswith("step 5")


def stub_story(calls, write_script=None, gen_images=None, thumbnail=None, check=None):
    """Stand-ins for Gemini, Cloudflare, TTS and the render; returns a function that puts the real ones back."""
    orig_check, runner.p.check_images = runner.p.check_images, check or (lambda j: {})  # every image matches
    def images(path, only=None, on_image=None):
        calls.append("images")
        (path.parent / "scenes").mkdir(exist_ok=True)
        for n in range(1, 7):
            (path.parent / "scenes" / f"{n:02d}.png").write_bytes(b"png")
            on_image(n, 6, n)
    orig = (runner.p.write_script, runner.p.split_scenes, runner.gen_images, runner.p.render, runner.start,
            runner.p.make_thumbnail, runner.analytics.videos, runner.p.source_text, runner.p.image_mode)
    runner.analytics.videos = lambda: []  # no YouTube feed
    runner.p.source_text = lambda topic: f"Article on {topic}."  # no Wikipedia
    runner.p.image_mode = lambda: "pc"  # this PC draws: every redraw the check asks for is made
    runner.p.write_script = write_script or (lambda topic, fmt="facts", source=None: calls.append("script") or "Once.")
    runner.p.split_scenes = lambda script, source="", searched=(): calls.append("scenes") or GOOD
    runner.gen_images = gen_images or images
    runner.p.render = lambda j, **kw: calls.append("render")
    runner.start = lambda fn, *args: None  # no background narration
    runner.p.make_thumbnail = thumbnail or (lambda j: calls.append("thumbnail"))
    def restore():
        (runner.p.write_script, runner.p.split_scenes, runner.gen_images, runner.p.render, runner.start,
         runner.p.make_thumbnail, runner.analytics.videos, runner.p.source_text, runner.p.image_mode) = orig
        runner.p.check_images = orig_check
    return restore


def test_one_job_draws_at_a_time():
    # On one graphics card, jobs draw their images in turn, whole jobs at a time: the first then renders while the
    # next draws, instead of every job finishing its images at the end.
    calls, active, overlap = [], [0], []
    def images(path, only=None, on_image=None):
        active[0] += 1
        overlap.append(active[0])
        threading.Event().wait(0.2)
        (path.parent / "scenes").mkdir(exist_ok=True)
        for n in range(1, 7):
            (path.parent / "scenes" / f"{n:02d}.png").write_bytes(b"png")
        active[0] -= 1
    restore = stub_story(calls, gen_images=images)
    try:
        jobs = [tmp_job("script_ok") for _ in range(2)]
        for j in jobs:
            (j / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
        threads = [threading.Thread(target=runner.advance, args=(j,)) for j in jobs]
        for t in threads: t.start()
        for t in threads: t.join(5)
    finally:
        restore()
    assert overlap == [1, 1], overlap


def test_advance_runs_to_video():
    # No stop for approval: one advance goes from a topic to the finished video, to be reviewed at the end.
    job, calls = tmp_job("drafted"), []
    (job / "topic.txt").write_text("t", encoding="utf-8")
    restore = stub_story(calls)
    try:
        runner.advance(job)
    finally:
        restore()
    assert calls == ["script", "scenes", "images", "render", "thumbnail"] and get_status(job) == "rendered", (
        runner.read_note(job))
    text = " | ".join(runner.read_log(job))
    for part in ("Writing script", "Script ready", "6 scenes ready", "Image 6/6 done", "Images ready", "Video ready"):
        assert part in text, (part, text)
    assert text.index("Script ready") < text.index("6 scenes ready") < text.index("Images ready")


def test_article_is_saved_for_the_script_and_scenes():
    # The story's Wikipedia article is fetched once, kept in source.txt (empty: none found) and given to the script,
    # the scenes (title, caption, creature, pictures) and later the description; a retry or remake reuses it.
    got, calls = [], []
    restore = stub_story(calls, write_script=lambda topic, fmt="facts", source=None: got.append(source) or "Once.")
    runner.p.split_scenes = lambda script, source="", searched=(): got.append(source) or seen.append(searched) or GOOD
    seen, orig_searched = [], runner.p.searched_phrases
    runner.p.searched_phrases = lambda name: [f"{name.lower()} sightings"]  # YouTube's autocomplete for the name
    try:
        job = tmp_job("drafted")
        (job / "topic.txt").write_text("Flatwoods monster", encoding="utf-8")
        runner.advance(job)
        assert got == ["Article on Flatwoods monster."] * 2, got
        assert seen == [["flatwoods monster sightings"]]  # what people search for it, for the title and tags
        assert (job / "source.txt").read_text(encoding="utf-8") == "Article on Flatwoods monster."
        assert "source.txt" not in runner.REMADE  # the record, not made from the script: kept across remakes
        for saved in ("Saved article.", ""):  # saved before, or looked and found none: never fetched again
            job, got[:] = tmp_job("drafted"), []
            (job / "topic.txt").write_text("t", encoding="utf-8")
            (job / "source.txt").write_text(saved, encoding="utf-8")
            runner.p.source_text = lambda topic: 1 / 0
            runner.advance(job)
            assert got == [saved] * 2 and get_status(job) == "rendered", (got, runner.read_note(job))
        job, got[:] = tmp_job("script_ok"), []  # older jobs: no source.txt, no article
        (job / "script.txt").write_text("s", encoding="utf-8")
        runner.advance(job)
        assert got == [""] and get_status(job) == "rendered", runner.read_note(job)
    finally:
        restore()
        runner.p.searched_phrases = orig_searched


def test_images_that_miss_their_words_are_redrawn_once():
    # Gemini's look at the drawn images: the ones that don't show their words get new prompts and are redrawn once,
    # never checked again; a check that fails (quota, no key, bad reply) never stops the video, a Cancel does.
    def run(check, mode="pc"):
        job, calls, drawn, checked = tmp_job("script_ok"), [], [], []
        scenes = [{**s, "shows_creature": True} for s in GOOD["scenes"]]
        (job / "scenes.json").write_text(json.dumps({**GOOD, "creature": "a ten-foot hooded giant", "scenes": scenes}),
                                         encoding="utf-8")
        def images(path, only=None, on_image=None):
            drawn.append(only)
            (path.parent / "scenes").mkdir(exist_ok=True)
            for n in sorted(only or range(1, 7)):
                (path.parent / "scenes" / f"{n:02d}.png").write_bytes(b"png")
                on_image(n, 6, n)
        restore = stub_story(calls, gen_images=images, check=lambda j: checked.append(j) or check(j))
        runner.p.image_mode = lambda: mode
        try:
            runner.advance(job)
        finally:
            restore()
        return job, drawn, len(checked), " | ".join(runner.read_log(job))
    fixes = {5: "a barn owl on a branch", 2: "the creature, a ten-foot hooded giant, by a moose calf"}
    job, drawn, checks, log = run(lambda j: dict(fixes))
    assert drawn == [None, {2, 5}] and checks == 1 and "Redrawing scenes 2, 5 to match their words" in log, log
    scenes = pipeline._scenes(job)["scenes"]
    assert [s["image_prompt"] for s in scenes] == ["p0", fixes[2], "p2", "p3", fixes[5], "p5"]  # saved for Regenerate
    assert [s["shows_creature"] for s in scenes] == [True, True, True, True, False, True]
    assert get_status(job) == "rendered" and not runner.read_note(job)
    # The owl-only fix is drawn without the creature's description, so the redraw can't bring the monster back.
    prompts, orig = [], (pipeline.cf_image, pipeline.image_mode)
    pipeline.cf_image = lambda prompt, ref, size=None: prompts.append(prompt) or b"\x89PNG fake"
    pipeline.image_mode = lambda: "cloud"
    try:
        pipeline.gen_images(job / "scenes.json", only={2, 5})
    finally:
        pipeline.cf_image, pipeline.image_mode = orig
    tail = " The creature, drawn exactly like this: a ten-foot hooded giant"
    assert sorted(p.endswith(tail) for p in prompts) == [False, True]
    assert [p for p in prompts if "barn owl" in p][0].endswith("a barn owl on a branch"), prompts
    # Cloudflare only (the weekly batch on GitHub): its ~60 free images a day allow redrawing the opening frame only.
    job, drawn, checks, log = run(lambda j: {1: "the creature, whole", 4: "a lantern"}, mode="cloud")
    assert drawn == [None, {1}] and "scenes 4 kept as drawn" in log, log
    assert [s["image_prompt"] for s in pipeline._scenes(job)["scenes"]][:4] == ["the creature, whole", "p1", "p2", "p3"]
    job, drawn, checks, log = run(lambda j: dict(fixes), mode="cloud")
    assert drawn == [None] and get_status(job) == "rendered"
    def quota(j):
        raise QuotaError("Gemini free-tier quota hit")
    for broken in (quota, lambda j: 1 / 0):
        job, drawn, checks, log = run(broken)
        assert drawn == [None] and checks == 1 and get_status(job) == "rendered" and not runner.read_note(job)
        assert "Image check skipped" in log, log
    def cancel(j):
        raise pipeline.Cancelled("cancelled")
    job, drawn, checks, log = run(cancel)
    assert get_status(job) == "script_ok" and runner.read_note(job) == runner.CANCELLED_NOTE


def test_script_format_is_picked_and_saved():
    # Each new script gets a format, saved in format.txt; jobs not yet posted count as pending, so a run of new jobs
    # (the weekly batch) tries the untried formats in turn. A job with a format keeps it; analytics never fails one.
    orig, written = pipeline.JOBS, []
    pipeline.JOBS = Path(tempfile.mkdtemp())
    restore = stub_story([], write_script=lambda topic, fmt="facts", source=None: written.append(fmt) or "Once.")
    try:
        made = [new_job(f"Story {n}") for n in range(3)]
        for job in made[:2]:
            runner.advance(job)
        (made[2] / "format.txt").write_text("theories", encoding="utf-8")
        runner.analytics.videos = lambda: 1 / 0
        runner.advance(made[2])
        assert runner._pick_format() == "facts"  # a broken feed falls back, never fails the script
    finally:
        restore()
        pipeline.JOBS = orig
    assert [pipeline.job_format(j) for j in made] == written == ["facts", "story", "theories"]


def test_failed_thumbnail_keeps_the_video():
    job, calls = tmp_job("images_ok"), []
    (job / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
    def broken(j):
        raise ValueError("scene 1 has no image")
    restore = stub_story(calls, thumbnail=broken)
    try:
        runner.advance(job)
    finally:
        restore()
    assert get_status(job) == "rendered" and not runner.read_note(job)
    assert "Thumbnail failed: scene 1 has no image" in " | ".join(runner.read_log(job))


def test_reject_during_script_or_images_wins():
    # A Reject that lands while a step works must never be turned back on by the automatic approval.
    script_job, image_job, calls = tmp_job("drafted"), tmp_job("drafted"), []
    for j in (script_job, image_job):
        (j / "topic.txt").write_text("t", encoding="utf-8")
    def reject_then_write(topic, fmt="facts", source=None):  # no Cancel flag: only the status check stops it
        set_status(script_job, "rejected")
        return "Once."
    def reject_mid_images(path, only=None, on_image=None):  # what the Reject button does: status, then Cancel
        set_status(image_job, "rejected")
        runner.cancel(image_job)
        on_image(1, 6, 1)
    restore = stub_story(calls, write_script=reject_then_write)
    try:
        runner.advance(script_job)
        restore()
        restore = stub_story(calls, gen_images=reject_mid_images)
        runner.advance(image_job)
    finally:
        restore()
    assert calls == ["script", "scenes"], calls
    for j in (script_job, image_job):
        assert get_status(j) == "rejected" and runner.read_note(j) == "" and not runner.is_busy(j)


SKIT = {"title": "The fridge prank", "description": "Mia did it.", "tags": ["prank"], "thumb": "Why",
        "locations": {"kitchen": "a kitchen"}, "reveal_key": "ringtone",
        "lines": [{"who": "Ben", "say": "Why is it screaming?", "face": "shocked", "do": "shake", "sfx": "sting",
                   "where": "kitchen", "reveal": False, "tone": "shout"},
                  {"who": "Mia", "say": "I swapped your ringtone.", "face": "smug", "do": "point", "sfx": "",
                   "where": "kitchen", "reveal": True, "tone": "sarcastic"}]}


@contextlib.contextmanager
def skit_stubs(fail_render: list | None = None):
    """Gemini, backgrounds, voices and the renderer stubbed; records what was called."""
    import analytics, skit, skit_video, voices
    calls = []
    orig = (pipeline.JOBS, skit.write_skit, skit_video.backgrounds, voices.speak, skit_video.render_skit,
            skit_video.skit_thumbnail, analytics.pick_format, voices.release)
    pipeline.JOBS = Path(tempfile.mkdtemp())
    skit.write_skit = lambda topic, cast, niche: calls.append(("write", topic)) or json.loads(json.dumps(SKIT))
    skit_video.backgrounds = lambda job, data: calls.append(("draw",)) or {}
    def speak(text, voice, face, out, tone="normal"):
        calls.append(("speak", text, tone))
        calls.append(("card held", pipeline._gpu_lock.locked()))  # Lantern's Redo image waits meanwhile
        out.write_bytes(b"wav")
        return out
    voices.speak = speak
    voices.release = lambda: calls.append(("release",)) or calls.append(("card held", pipeline._gpu_lock.locked()))
    def render(job, data, cast, wavs, say=None, images=None, cancelled=None):
        if fail_render:
            raise RuntimeError(fail_render.pop())
        calls.append(("render", [w.name for w in wavs]))
        (job / "video.mp4").write_bytes(b"video")
        return job / "video.mp4"
    skit_video.render_skit = render
    skit_video.skit_thumbnail = lambda job, data, cast, images=None: (job / "thumbnail.jpg").write_bytes(b"jpg")
    analytics.pick_format = lambda *a, **k: calls.append(("format",)) or "facts"
    try:
        yield calls
    finally:
        (pipeline.JOBS, skit.write_skit, skit_video.backgrounds, voices.speak, skit_video.render_skit,
         skit_video.skit_thumbnail, analytics.pick_format, voices.release) = orig


def test_skit_job_runs_to_rendered():
    with skit_stubs() as calls:
        job = new_job("The fridge prank", channel="skits")
        runner.advance(job)
        assert get_status(job) == "rendered", runner.read_note(job)
        assert ("format",) not in calls  # skits are not in Lantern's story-format test
        assert calls[0] == ("write", "The fridge prank") and ("draw",) in calls
        assert [c[1:] for c in calls if c[0] == "speak"] == [("Why is it screaming?", "shout"),
                                                             ("I swapped your ringtone.", "sarcastic")]
        assert ("render", ["01.wav", "02.wav"]) in calls
        # one graphics card: the backgrounds are drawn, then the voices made, then Chatterbox lets go of the card
        kinds = [c[0] for c in calls]
        assert kinds.index("draw") < kinds.index("speak") and kinds.index("release") > max(
            i for i, k in enumerate(kinds) if k == "speak")
        assert all(c[1] for c in calls if c[0] == "card held")  # no local image (Redo too) meanwhile
        assert not pipeline._gpu_lock.locked()
        assert json.loads((job / "skit.json").read_text(encoding="utf-8"))["title"] == "The fridge prank"
        assert (job / "thumbnail.jpg").exists() and "Format:" not in (job / "caption.txt").read_text(encoding="utf-8")
        assert runner.unfinished(job) is False


def test_skit_error_noted_and_retry_resumes():
    with skit_stubs(fail_render=["ffmpeg broke"]) as calls:
        job = new_job("The fridge prank", channel="skits")
        runner.advance(job)
        assert get_status(job) == "images_ok" and "ffmpeg broke" in runner.read_note(job)
        assert runner.unfinished(job)  # resume_all picks it up again
        spoken = sum(c[0] == "speak" for c in calls)
        runner.advance(job)  # Retry: the voices made before are kept, only the render runs again
        assert get_status(job) == "rendered" and runner.read_note(job) == ""
        assert sum(c[0] == "speak" for c in calls) == spoken and sum(c[0] == "write" for c in calls) == 1


def test_skit_rework_remakes_the_short():
    import skit
    with skit_stubs() as calls:
        job = new_job("The fridge prank", channel="skits")
        runner.advance(job)
        orig = skit.rework_skit
        better = json.loads(json.dumps(SKIT))
        better["lines"][0]["say"] = "Why is the fridge yelling?"
        skit.rework_skit = lambda data, topic, cast, niche: better
        try:
            assert runner.allowed("rework_skit", get_status(job))
            runner.rework_skit(job)
        finally:
            skit.rework_skit = orig
        assert get_status(job) == "rendered" and runner.read_note(job) == ""
        assert ("speak", "Why is the fridge yelling?", "shout") in calls  # voiced again from the new skit
        assert json.loads((job / "skit.json").read_text(encoding="utf-8"))["lines"][0]["say"] == "Why is the fridge yelling?"


@contextlib.contextmanager
def episode_stubs(lantern: bool = True, episode=None, rework=None, facts='{"problems": []}', fail_render=None,
                  wavs: bool = False):
    """Episode 3 of a season with 2 made, in temporary seasons and jobs folders. Gemini answers the episode prompt
    with episode (a reply dict; test_episode's good one by default), the rework prompt with rework and the facts
    prompt with facts (an exception is raised; a list answers each call in turn); the pictures, voices, render,
    thumbnail and episode_shorts are stubbed. Yields (key, season folder, calls); Gemini's are ("gemini", part, prompt).
    wavs: the voices are real wav files, 5 s a line (the 108 lines run 9:16), for what reads their lengths.
    """
    import sys, types, wave
    import episode as episode_mod, episode_video, series, voices
    from test_episode import ARTICLE, lantern_season, reply, skit_season
    key, tmp, calls = ("lantern" if lantern else "skits"), Path(tempfile.mkdtemp()), []
    season = {k: v for k, v in (lantern_season() if lantern else skit_season()).items() if k != "source_text"}
    folder = tmp / key / "seasons" / pipeline.slugify(season["title"])
    series.save(folder, season)
    if lantern:
        (folder / "source.txt").write_text(ARTICLE, encoding="utf-8")
    def gemini(prompt, json_mode=False, images=(), timeout=60):
        part = ("facts" if "Check the facts" in prompt else "rework" if "A draft of this episode" in prompt else
                "episode")
        calls.append(("gemini", part, prompt))
        answer = {"facts": facts, "rework": rework, "episode": episode or reply(lantern)}[part]
        answer = answer.pop(0) if isinstance(answer, list) else answer
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer)
    def speak(text, voice, face, out, tone="normal"):
        calls.append(("speak", voice))
        if not wavs:
            return out.write_bytes(b"wav")
        with wave.open(str(out), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(100)
            w.writeframes(b"\0\0" * 500)
    def render(job, ep, key, wavs, images, props, say, cancelled):
        if fail_render:
            raise RuntimeError(fail_render.pop())
        calls.append(("render", key, len(wavs)))
        say("Drawing the episode's frames…")
        (job / "video.mp4").write_bytes(b"video")
    shorts = types.ModuleType("episode_shorts")
    shorts.make_shorts = lambda job: calls.append(("shorts", job.name)) or (job / "shorts.json").write_text("{}")
    shorts.missing = lambda job: not (job / "shorts.json").exists()  # Fix all removes it: Shorts are cut anew
    orig = (pipeline.JOBS, pipeline.gemini, series.seasons_dir, episode_video.season_images, voices.speak,
            voices.release, episode_video.render_episode, episode_video.episode_thumbnail,
            sys.modules.get("episode_shorts"), os.environ.get("VOICE_FILE"))
    pipeline.JOBS, pipeline.gemini, series.seasons_dir = tmp / "jobs", gemini, lambda k: tmp / k / "seasons"
    episode_video.season_images = lambda f, ep: calls.append(("pictures", f.name)) or ({}, {})  # drawn or found
    voices.speak, voices.release = speak, lambda: calls.append(("release",))
    episode_video.render_episode = render
    episode_video.episode_thumbnail = lambda job, ep, season, n, images: calls.append(("thumbnail", n))
    sys.modules["episode_shorts"], os.environ["VOICE_FILE"] = shorts, "narrator.wav"
    episode_mod._problems.cache_clear()
    try:
        yield key, folder, calls
    finally:
        (pipeline.JOBS, pipeline.gemini, series.seasons_dir, episode_video.season_images, voices.speak,
         voices.release, episode_video.render_episode, episode_video.episode_thumbnail) = orig[:8]
        sys.modules.pop("episode_shorts") if orig[8] is None else sys.modules.__setitem__("episode_shorts", orig[8])
        os.environ.pop("VOICE_FILE") if orig[9] is None else os.environ.__setitem__("VOICE_FILE", orig[9])
        episode_mod._problems.cache_clear()


def test_episode_runs_to_video():
    # One advance: Gemini writes the episode, it passes its checks (facts against the article), the season's pictures
    # are drawn and the narrator voices it in one turn on the card, then the video, its thumbnail, the season's story
    # so far and the episode's Shorts.
    import series
    with episode_stubs() as (key, folder, calls):
        job, orig = runner.new_episode(key), runner._phone_copy
        runner._phone_copy = lambda job, pin=True: calls.append(("phone", job.name))
        try:
            runner.advance(job)
        finally:
            runner._phone_copy = orig
        assert get_status(job) == "rendered" and not runner.read_note(job), runner.read_note(job)
        assert json.loads((job / "episode.json").read_text(encoding="utf-8")) == {"season": folder.name, "n": 3}
        ep = json.loads((job / "episode_script.json").read_text(encoding="utf-8"))
        assert ep["day_range"] == "Day 12-16" and len(ep["lines"]) == 108
        assert [c[1] for c in calls if c[0] == "gemini"] == ["episode", "facts"]  # no rework
        kinds = [c[0] for c in calls if c[0] != "gemini"]
        assert kinds[:110] == ["pictures"] + ["speak"] * 108 + ["release"], kinds  # one turn on the card
        assert kinds[-4:] == ["render", "thumbnail", "shorts", "phone"], kinds  # then its phone kit, as every video
        assert {c[1] for c in calls if c[0] == "speak"} == {"narrator.wav"}  # "You": the narrator's VOICE_FILE
        assert ("render", "lantern", 108) in calls and calls.count(("shorts", job.name)) == 1
        text = " | ".join(runner.read_log(job, 100))
        steps = ("Writing the episode", "Episode script ready", "Drawing the season's pictures", "Making the voices",
                 "Pictures and voices ready", "Drawing the episode's frames", "Video ready", "Ep. 3 added to")
        assert [text.find(s) for s in steps] == sorted(text.find(s) for s in steps) and -1 not in [
            text.find(s) for s in steps], text
        assert series.load(folder)["episodes"][-1] == {"n": 3, "job": job.name, "day_range": "Day 12-16",
                                                       "summary": ep["summary"]}
        assert {"episode_script.json", "plain.json"} <= set(runner.REMADE) and not runner.unfinished(job)
        # its facts verdict, saved for its page, which never asks Gemini itself
        assert json.loads((job / runner.FACTS).read_text(encoding="utf-8")) == [
            True, "Facts: what it names matches the article “Mothman”"]


def test_episode_retry_makes_missing_shorts():
    # A rendered episode whose Shorts weren't all made (Gemini's quota) stays stalled, so its page shows Retry; Retry
    # makes the missing ones and redoes nothing else.
    import sys
    with episode_stubs() as (key, folder, calls):
        job, orig, stub = runner.new_episode(key), runner._phone_copy, sys.modules["episode_shorts"]
        make = stub.make_shorts
        runner._phone_copy = lambda job, pin=True: calls.append(("phone", job.name))

        def quota(job):
            raise pipeline.QuotaError("Gemini free-tier quota hit")
        stub.make_shorts = quota
        try:
            runner.advance(job)
            assert get_status(job) == "rendered" and runner.stalled(job) and runner.unfinished(job)
            assert "Press Retry to make the rest" in " | ".join(runner.read_log(job, 100))
            stub.make_shorts, made = make, len(calls)
            runner.advance(job)  # Retry
            assert [c[0] for c in calls[made:]] == ["shorts", "phone"] and not runner.stalled(job)
        finally:
            runner._phone_copy = orig


def test_fix_all_estimates_a_rewrite_at_its_engine_rate():
    # Fix all on an episode with no voices judges it, and its rewrite, as its page does: episode_checks' estimate at
    # the engine's rate (seconds None), never skit.estimate_seconds' 2.6.
    import shutil
    from test_episode import reply
    with episode_stubs(lantern=False, rework=reply(False)) as (key, folder, calls):
        job, orig = runner.new_episode(key), runner._checked
        runner.advance(job)
        shutil.rmtree(job / "lines")  # its voices are gone
        seen = []

        def checked(ep, season, n, seconds=None):
            seen.append(seconds)
            return (["Ending: subscribe and watch Ep. 4"] if len(seen) == 1 else []), None
        runner._checked = checked
        try:
            runner.rework_episode(job)
        finally:
            runner._checked = orig
        assert seen[:2] == [None, None], seen


def test_rendered_episode_records_again():
    # A rendered episode missing from its season's story (its record failed after the render) is stalled: Retry
    # records it again and remakes nothing.
    import series
    with episode_stubs() as (key, folder, calls):
        job, orig = runner.new_episode(key), runner._phone_copy
        runner._phone_copy = lambda job, pin=True: calls.append(("phone", job.name))
        try:
            runner.advance(job)
            assert not runner.stalled(job)
            series.unrecord(folder, job)
            assert runner.unrecorded(job) and runner.stalled(job) and runner.unfinished(job)
            made = len(calls)
            runner.advance(job)  # Retry
            assert job.name in {e["job"] for e in series.load(folder)["episodes"]} and not runner.stalled(job)
            assert [c[0] for c in calls[made:]] == ["phone"]  # no voices, render or Shorts again
            ep = json.loads((job / "episode_script.json").read_text(encoding="utf-8"))
            assert set(ep["locations"]) <= set(series.load(folder)["locations"])  # its places joined the season's
        finally:
            runner._phone_copy = orig


def test_episode_gemini_budget():
    # At most about 10 Gemini requests an episode (Task 12's ruling), counted through every real step that asks it:
    # the write, its facts, one look at all its new pictures, the Shorts' pick and their posts (each with its pinned
    # comment), and the episode's pinned comment. With a rework: its facts again. Its Shorts' kits ask nothing more.
    import sys
    import episode_shorts, episode_video
    from test_episode import reply
    from test_episode_shorts import picked, posts
    from test_episode_video import png_bytes
    real_images, draw = episode_video.season_images, pipeline.draw
    bad, fixed = reply(), reply()
    bad["cold_open"][0]["face"] = "neutral"  # the hook fails: one rework, in new words (its facts asked again)
    fixed["closing"][0]["say"] = "Subscribe, and watch Episode 4 to see who is there."
    for lantern, first, expected in (
            (True, None, ["episode", "facts", "look", "pick", "posts", "comment"]),
            (True, bad, ["episode", "facts", "rework", "facts", "look", "pick", "posts", "comment"]),
            (False, None, ["episode", "look", "pick", "posts", "comment"])):
        with episode_stubs(lantern, episode=first, rework=fixed, wavs=True) as (key, folder, calls):
            stub, started = pipeline.gemini, []

            def gemini(prompt, json_mode=False, images=(), timeout=60):
                kind = ("look" if "Each picture below" in prompt else "pick" if "Pick the moments" in prompt else
                        "posts" if "Write the posts" in prompt else "comment" if "first comment the channel" in prompt
                        else None)
                if kind is None:  # the write, its rework and its facts
                    return stub(prompt, json_mode, images, timeout)
                calls.append(("gemini", kind, prompt))
                return {"look": '{"wrong": []}', "pick": picked((3, 9), (45, 51)), "posts": posts(2),
                        "comment": '{"comment": "Run?"}'}[kind]
            pipeline.gemini, pipeline.draw = gemini, lambda prompt, ref, size=None: png_bytes()
            episode_video.season_images, sys.modules["episode_shorts"] = real_images, episode_shorts
            orig_start = runner.start
            runner.start = lambda fn, *args: started.append(args[0])
            try:
                job = runner.new_episode(key)
                runner.advance(job)
                for short in started:  # each Short's phone kit: its pinned comment came with its post
                    runner.pin_comment(short)
            finally:
                runner.start, pipeline.draw = orig_start, draw
            asked = [c[1] for c in calls if c[0] == "gemini"]
            assert asked == expected and len(asked) <= 10, (lantern, asked)
            assert get_status(job) == "rendered" and len(started) == 2 and not runner.stalled(job)


def test_new_episode_refuses():
    # One episode of a season at a time, each written from the story so far: none while one is being made, none past
    # the season's end.
    import series
    with episode_stubs(lantern=False) as (key, folder, calls):
        try:
            runner.new_episode("lantern")  # no season on this channel
            raise AssertionError("made an episode with no season")
        except ValueError:
            pass
        job = runner.new_episode(key)
        assert (job / "topic.txt").read_text(encoding="utf-8") == "Prank War: The Thermostat Ep. 3"
        assert (job / "channel.txt").read_text(encoding="utf-8") == key and get_status(job) == "drafted"
        assert json.loads((job / "episode.json").read_text(encoding="utf-8")) == {"season": folder.name, "n": 3}
        for status in ("drafted", "script_ok", "images_ok"):  # still being made
            set_status(job, status)
            try:
                runner.new_episode(key)
                raise AssertionError(f"made a second episode while one was {status}")
            except ValueError:
                pass
        set_status(job, "rejected")  # not made after all: Ep. 3 again
        again = runner.new_episode(key)
        assert json.loads((again / "episode.json").read_text(encoding="utf-8"))["n"] == 3
        set_status(again, "rendered")
        series.record(folder, 3, again, "Day 12-16", "Jake wins a round.")
        assert json.loads((runner.new_episode(key) / "episode.json").read_text(encoding="utf-8"))["n"] == 4
        season = series.load(folder)
        series.save(folder, {**season, "episodes": [{**season["episodes"][0], "n": n} for n in range(1, 8)]})
        for j in runner.jobs():
            set_status(j, "done")
        try:
            runner.new_episode(key)  # all 7 made: the dashboard offers a new season instead
            raise AssertionError("made an episode past the season's end")
        except ValueError:
            pass
        assert len(runner.jobs()) == 3


def test_episode_retry_keeps_work():
    # A render that fails leaves the script, pictures and voices; Retry only renders again.
    import series
    with episode_stubs(lantern=False, fail_render=["ffmpeg broke"]) as (key, folder, calls):
        job = runner.new_episode(key)
        runner.advance(job)
        assert get_status(job) == "images_ok" and "ffmpeg broke" in runner.read_note(job)
        assert runner.unfinished(job) and len(series.load(folder)["episodes"]) == 2  # not recorded yet
        made = [c for c in calls if c[0] in ("gemini", "speak")]
        assert len(made) == 1 + 108 and ("render", key, 108) not in calls
        runner.advance(job)
        assert get_status(job) == "rendered" and runner.read_note(job) == ""
        assert [c for c in calls if c[0] in ("gemini", "speak")] == made and ("render", key, 108) in calls
        assert [e["n"] for e in series.load(folder)["episodes"]] == [1, 2, 3]


def test_episode_rework_keeps_the_better_script():
    # A failing check gets one rework; whichever version passes more checks is kept, and one still failing is named
    # in the log, then made: the job page shows its checks for Fix all.
    from test_episode import reply
    bad = reply(False)
    bad["closing"][0]["say"] = "See you next time."  # no subscribe ask
    worse = reply(False)
    worse["cold_open"][0]["face"], worse["closing"][0]["say"] = "neutral", "Bye."
    with episode_stubs(lantern=False, episode=bad, rework=reply(False)) as (key, folder, calls):
        job = runner.new_episode(key)
        runner.advance(job)
        assert [c[1] for c in calls if c[0] == "gemini"] == ["episode", "rework"] and get_status(job) == "rendered"
        assert "Subscribe" in json.loads((job / "episode_script.json").read_text(encoding="utf-8"))["lines"][-1]["say"]
    with episode_stubs(lantern=False, episode=bad, rework=worse) as (key, folder, calls):
        job = runner.new_episode(key)
        runner.advance(job)
        assert [c[1] for c in calls if c[0] == "gemini"] == ["episode", "rework"] and get_status(job) == "rendered"
        assert json.loads((job / "episode_script.json").read_text(encoding="utf-8"))["lines"][-1]["say"] == (
            "See you next time.")
        assert "Ending:" in " | ".join(runner.read_log(job, 100))


def test_episode_unchecked_facts_stop_before_the_pictures():
    # Gemini couldn't check the facts: no rework (it can't help), and nothing is drawn, voiced or rendered until the
    # facts are checked. The script is kept, so Retry only checks again.
    with episode_stubs(facts=QuotaError("Gemini free-tier quota hit")) as (key, folder, calls):
        job = runner.new_episode(key)
        runner.advance(job)
        assert get_status(job) == "drafted" and (job / "episode_script.json").exists()
        assert runner.read_note(job) == "Facts couldn't be checked (Gemini busy); press Retry later"
        assert [c[1] for c in calls] == ["episode", "facts"]  # no rework, no pictures, voices or render
        assert runner.unfinished(job)  # the daily run tries again
        (folder / "source.txt").unlink()  # the season's article lost: nothing to check the facts against
        runner.advance(job)
        assert get_status(job) == "drafted" and len(calls) == 2, calls
        assert "article" in runner.read_note(job) and str(folder / "source.txt") in runner.read_note(job)
    with episode_stubs() as (key, folder, calls):  # the article back, and Gemini
        pipeline.JOBS = job.parent  # the same job, Gemini back: checked, then made
        runner.advance(job)
        assert get_status(job) == "rendered" and not runner.read_note(job)
        assert [c[1] for c in calls if c[0] == "gemini"] == ["facts"]


def test_episode_facts_found_on_retry_get_the_one_rework():
    # Facts Gemini couldn't check stop the job before any rework, so the one rework, on Retry, fixes the facts too;
    # it is never sent a check that got no verdict, and never repeated.
    from test_episode import reply
    bad, better = reply(), reply()
    for ep in (bad, better):
        ep["cold_open"][0]["face"] = "neutral"  # the hook fails, in the rework too
    bad["closing"][0]["say"] = "See you next time."  # no subscribe ask
    problem = '{"problems": [{"claim": "in 1967", "fix": "November 15, 1966"}]}'
    busy = QuotaError("Gemini free-tier quota hit")
    with episode_stubs(episode=bad, rework=better, facts=[busy, problem, busy, '{"problems": []}']) as (
            key, folder, calls):
        job = runner.new_episode(key)
        runner.advance(job)  # the facts unchecked: stopped, no rework yet
        assert get_status(job) == "drafted" and [c[1] for c in calls] == ["episode", "facts"]
        runner.advance(job)  # Retry: a facts problem and the ending; one rework, whose facts Gemini couldn't check
        assert [c[1] for c in calls] == ["episode", "facts", "facts", "rework", "facts"]
        assert get_status(job) == "drafted" and "Gemini busy" in runner.read_note(job)
        [asked] = [c[2] for c in calls if c[1] == "rework"]
        assert "the article doesn't back" in asked and "Ending:" in asked and "couldn't be checked" not in asked
        saved = json.loads((job / "episode_script.json").read_text(encoding="utf-8"))
        assert saved["reworked"] and "Subscribe" in saved["lines"][-1]["say"]  # the better one, kept
        runner.advance(job)  # Retry again: checked, and its hook still fails, but never reworked twice
        assert [c[1] for c in calls if c[0] == "gemini"] == ["episode", "facts", "facts", "rework", "facts", "facts"]
        assert get_status(job) == "rendered" and not runner.read_note(job)
        assert "still failing: Hook" in " | ".join(runner.read_log(job, 100))


def test_episode_fix_all():
    # The episode page's Fix all: Gemini rewrites it to pass its failing checks; a better version is made again from
    # its script (facts checked, voices, video, story so far, Shorts), and the Shorts cut from the old one and not yet
    # posted are rejected. A rewrite that does no better leaves the finished episode as it was.
    import series
    from test_episode import reply
    bad, worse, better = reply(False), reply(False), reply(False)
    bad["closing"][0]["say"] = "See you next time."  # no subscribe ask
    worse["cold_open"][0]["face"], worse["closing"][0]["say"] = "neutral", "Bye."
    better["summary"] = "Mia hides the balloons on the rooftop. Ben never finds them."  # a new story, days and place
    better["locations"] = {**better["locations"], "rooftop": "a flat city rooftop at dusk"}
    for c in better["chapters"]:
        c["day"] = f"Day {int(c['day'].split()[1]) + 1}"
    with episode_stubs(lantern=False, episode=bad, rework=[worse, better, worse], wavs=True) as (
            key, folder, calls):
        job = runner.new_episode(key)
        runner.advance(job)  # its one rework did worse: made with the ending still failing
        assert get_status(job) == "rendered" and "Ending:" in " | ".join(runner.read_log(job, 100))
        shorts = []
        for status in ("rendered", "done"):
            short = pipeline.new_job(f"Short {status}", channel=key)
            (short / "from_episode.json").write_text(json.dumps({"season": folder.name, "n": 3,
                                                                  "episode_job": job.name}), encoding="utf-8")
            set_status(short, status)
            shorts.append(short)
        made = len(calls)
        runner.rework_episode(job)
        [asked] = [c[2] for c in calls[made:] if c[:2] == ("gemini", "rework")]
        assert "Ending:" in asked and get_status(job) == "rendered" and not runner.read_note(job)
        ep = json.loads((job / "episode_script.json").read_text(encoding="utf-8"))
        assert "Subscribe" in ep["lines"][-1]["say"] and ep["reworked"]
        assert [c[0] for c in calls[made:]].count("speak") == 108  # voiced again, then made again
        assert ("render", key, 108) in calls[made:] and ("shorts", job.name) in calls[made:]
        assert [get_status(s) for s in shorts] == ["rejected", "done"]  # the posted one stays posted
        entry = series.load(folder)["episodes"][-1]  # the remade version's, never the old one's
        assert entry["job"] == job.name and entry["summary"] == better["summary"] and entry["day_range"] == "Day 13-17"
        assert series.load(folder)["locations"]["rooftop"] == "a flat city rooftop at dusk" and not runner.stalled(job)
        ep["lines"][-1]["say"] = "See you next time."  # failing again; the next rewrite does worse
        (job / "episode_script.json").write_text(json.dumps(ep), encoding="utf-8")
        made = len(calls)
        runner.rework_episode(job)
        assert get_status(job) == "rendered" and (job / "video.mp4").exists() and (job / "lines").is_dir()
        assert "stays as it was" in runner.read_note(job)
        assert calls[made:] == [("gemini", "rework", calls[-1][2])]  # Roommate Wars: no facts to check
        assert json.loads((job / "episode_script.json").read_text(encoding="utf-8"))["lines"][-1]["say"] == (
            "See you next time.")
        (job / "youtube.txt").write_text("https://youtube.com/watch?v=abc", encoding="utf-8")
        made = len(calls)
        runner.rework_episode(job)  # on YouTube already: never made again, not even asked
        assert "on YouTube already" in runner.read_note(job) and calls[made:] == [] and get_status(job) == "rendered"


def test_episode_rejected_as_it_is_recorded_leaves_the_story():
    # A Reject landing just as the finished episode is recorded: it leaves the story again, and no Shorts are cut.
    import series
    with episode_stubs(lantern=False) as (key, folder, calls):
        job, record = runner.new_episode(key), series.record
        series.record = lambda *args: (record(*args), set_status(job, "rejected"))
        try:
            runner.advance(job)
        finally:
            series.record = record
        assert [e["n"] for e in series.load(folder)["episodes"]] == [1, 2] and ("shorts", job.name) not in calls


def test_topics_per_channel():
    import channels
    orig = (runner.TOPICS, runner.NICHE, channels.CHANNELS)
    folder = Path(tempfile.mkdtemp())
    runner.TOPICS, runner.NICHE = folder / "lantern.txt", folder / "lantern-niche.txt"
    channels.CHANNELS = {**channels.CHANNELS, "skits": channels.Channel("skits", "Roommate Wars", "skit", folder / "s",
                                                                       "SKITS_CHANNEL_ID")}
    try:
        assert runner.topics_path() == runner.TOPICS and runner.niche_path("lantern") == runner.NICHE  # patchable
        assert runner.topics_path("skits") == folder / "s" / "topics.txt"
        (folder / "s").mkdir()
        runner.topics_path("skits").write_text("The fridge prank\nThe sock thief\n", encoding="utf-8")
        assert runner.pop_topic(runner.topics_path("skits")) == "The fridge prank"
        assert runner._lines(runner.topics_path("skits")) == ["The sock thief"]
    finally:
        runner.TOPICS, runner.NICHE, channels.CHANNELS = orig


def test_skit_suggest_appends_to_its_own_list():
    import channels, skit
    orig = (channels.CHANNELS, getattr(skit, "suggest_skit_topics", None), pipeline.JOBS)
    orig_start = runner.start
    folder = Path(tempfile.mkdtemp())
    channels.CHANNELS = {**channels.CHANNELS, "skits": channels.Channel("skits", "Roommate Wars", "skit", folder,
                                                                       "SKITS_CHANNEL_ID")}
    pipeline.JOBS = Path(tempfile.mkdtemp())
    (folder / "topics.txt").write_text("The sock thief: socks vanish\n", encoding="utf-8")
    (pipeline.JOBS / ".rivals-skits.json").write_text(json.dumps({"at": 0, "shorts": [  # viewers' comments on rivals
        {"id": "a", "comments": ["Do the fake spider one"]}]}), encoding="utf-8")
    calls = []

    def suggest(avoid, n=5, niche="", asked=(), theme=""):
        calls.append((avoid, list(asked), theme))
        return ["The sock thief: again", "The fake spider: under the pillow"]
    skit.suggest_skit_topics = suggest
    try:
        assert runner.suggest(channel="skits")
        while runner.SUGGESTING.is_set():
            time.sleep(0.05)
        assert runner._lines(folder / "topics.txt") == ["The sock thief: socks vanish",
                                                        "The fake spider: under the pillow"]  # no repeats
        assert "The sock thief: socks vanish" in calls[0][0] and calls[0][1] == ["Do the fake spider one"]
        # Find best: the best new skit in the theme starts at once (its job on the skits channel)
        (folder / "topics.txt").write_text("", encoding="utf-8")
        started, runner.start = [], lambda fn, *a: started.append((fn, *a)) if fn is runner.advance else fn(*a)
        assert runner.suggest("bugs", channel="skits")
        assert calls[1][2] == "bugs" and not runner.FIND_ERROR
        [(_, job)] = started
        assert (job / "topic.txt").read_text(encoding="utf-8") == "The sock thief: again"
        assert (job / "channel.txt").read_text(encoding="utf-8") == "skits"
        assert runner._lines(folder / "topics.txt") == ["The fake spider: under the pillow"]
    finally:
        runner.start = orig_start
        channels.CHANNELS, pipeline.JOBS = orig[0], orig[2]
        if orig[1]:
            skit.suggest_skit_topics = orig[1]
        else:
            del skit.suggest_skit_topics


def test_pinned_comment_written_once():
    # The first comment the channel pins under its own post, to start the comments: Gemini writes it once from the
    # post's title and description; the phone kit carries it, and a new script's video gets a new one.
    job = tmp_job("rendered")
    (job / "scenes.json").write_text(json.dumps({**GOOD, "title": "Mothman: the bridge", "caption": "Cap."}))
    (job / "video.mp4").write_bytes(b"v")
    asked, orig = [], pipeline.gemini
    pipeline.gemini = lambda prompt, json_mode=False: asked.append(prompt) or '{"comment": " Would you\\n cross it? "}'
    try:
        assert runner.pin_comment(job) == runner.pin_comment(job) == "Would you cross it?"
    finally:
        pipeline.gemini = orig
    assert len(asked) == 1 and "Mothman: the bridge" in asked[0] and "Cap." in asked[0]
    assert "Pinned comment: Would you cross it?" in runner.kit(job)[1]
    assert "comment.txt" in runner.REMADE


def test_voices_record_their_engine():
    # The post credits the engine that voiced the lines: each engine that voices any of them is kept in
    # lines/engine.txt; lines already voiced record nothing.
    import types, voices
    job, data, used = tmp_job("script_ok"), {"lines": [{"say": "Hi.", "who": "A", "face": "neutral"}] * 2}, []
    orig = voices.speak, voices.release, voices.ENGINE
    voices.speak = lambda text, voice, face, out, tone="normal": used.append(out.name) or out.write_bytes(b"wav")
    voices.release = lambda: None
    try:
        for engine, voiced, recorded in (("pocket", ["01.wav", "02.wav"], "pocket"), ("chatterbox", [], "pocket"),
                                         ("chatterbox", ["02.wav"], "chatterbox pocket")):
            voices.ENGINE, used[:] = types.SimpleNamespace(name=engine), []
            if voiced == ["02.wav"]:
                (job / "lines" / "02.wav").unlink()
            runner._voice_lines(job, data, {"A": (None, "a.wav")})
            assert used == voiced and (job / "lines" / "engine.txt").read_text(encoding="utf-8") == recorded
        voices.ENGINE, used[:] = voices.ChatterboxEngine(), []  # Lantern's narrator is Pocket's: credited as Pocket
        (job / "lines" / "engine.txt").unlink(), (job / "lines" / "01.wav").unlink()
        runner._voice_lines(job, data, {"A": (None, "bill_boerst")})
        assert used == ["01.wav"] and (job / "lines" / "engine.txt").read_text(encoding="utf-8") == "pocket"
    finally:
        voices.speak, voices.release, voices.ENGINE = orig


def test_episode_phone_kit():
    # An episode's phone copy: post.txt has its episode title (no #shorts), its description with the chapters, its
    # pinned comment (written from them) and the Made for kids = No line.
    from test_episode_shorts import made_episode
    with made_episode() as (job, folder, started):
        (job / "video.mp4").write_bytes(b"v")
        asked = []
        pipeline.gemini = lambda prompt, json_mode=False, images=(): asked.append(prompt) or '{"comment": "Run?"}'
        runner._phone_copy(job)
        post = (Path(os.environ["KIT_DIR"]) / job.name / "post.txt").read_text(encoding="utf-8")
    assert post.startswith("Survive the Mothman Ep. 3: Day 12-16 | The lights over the bunkers\n\n"
                           "You follow the lights.\n\nChapters:\n00:00 "), post
    assert "Pinned comment: Run?" in post and "Made for kids = No" in post and "#shorts" not in post
    assert len(asked) == 1 and "Survive the Mothman Ep. 3" in asked[0]


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
