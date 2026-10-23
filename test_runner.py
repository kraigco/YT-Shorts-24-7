import contextlib, io, json, os, tempfile, threading
from datetime import date, datetime
from pathlib import Path

import pipeline
import runner
from pipeline import QuotaError, get_status, new_job, set_status

GOOD = {"title": "T", "hashtags": ["a", "b"],
        "scenes": [{"narration": f"n{i}", "image_prompt": f"p{i}"} for i in range(6)]}


def tmp_job(status):
    job = Path(tempfile.mkdtemp())
    set_status(job, status)
    return job


def test_allowed():
    allowed = runner.allowed
    assert allowed("approve_script", "drafted") and not allowed("approve_script", "images_ok")
    assert allowed("save_script", "drafted") and not allowed("save_script", "script_ok")
    assert allowed("approve_images", "script_ok") and not allowed("approve_images", "rendered")
    assert allowed("posted", "rendered") and not allowed("posted", "script_ok")
    assert not allowed("reject", "done") and not allowed("regen", "drafted")
    assert not allowed("bogus", "drafted")


def test_advance_skips_busy_job():
    job = tmp_job("drafted")  # no topic.txt: if the guard fails, advance errors instead of calling Gemini
    runner.note(job, "old")
    runner.BUSY.add(job.name)
    try:
        runner.advance(job)
    finally:
        runner.BUSY.discard(job.name)
    assert not (job / "script.txt").exists() and runner.read_note(job) == "old"
    (job / "script.txt").write_text("s", encoding="utf-8")
    runner.advance(job)  # drafted with a script: waits for a human, no network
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


def test_regen_notes_quota():
    job = tmp_job("script_ok")
    def boom(*a, **k): raise QuotaError("Cloudflare Workers AI free allocation used up")
    orig, runner.gen_images = runner.gen_images, boom
    try:
        runner.regen_scene(job, 2)
        assert "quota" in runner.read_note(job).lower() and not runner.is_busy(job)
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
    assert calls == [(job / "scenes.json", {2}), (job / "scenes.json", {3})]
    assert runner.read_note(job) == ""


def test_note():
    job = Path(tempfile.mkdtemp())
    assert runner.read_note(job) == ""
    runner.note(job, "a" * 1000 + "b" * 1000)
    assert runner.read_note(job) == "a" * 500 + "b" * 1000
    runner.note(job, "")
    assert not (job / "note.txt").exists() and runner.read_note(job) == ""


def test_daily_survives_bad_job():
    orig = (pipeline.JOBS, runner.TOPICS, runner.advance)
    started = []
    try:
        pipeline.JOBS = Path(tempfile.mkdtemp())
        bad, todo = new_job("bad"), new_job("todo")  # todo: drafted with no script, so stalled
        set_status(bad, "script_ok")
        (bad / "scenes.json").write_text("{corrupt")
        runner.TOPICS = pipeline.JOBS / "topics.txt"
        runner.TOPICS.write_text("Next topic\n", encoding="utf-8")
        runner.advance = started.append
        runner.daily()
    finally:
        pipeline.JOBS, runner.TOPICS, runner.advance = orig
    assert len(started) == 2 and started[0] == todo
    assert (started[1] / "topic.txt").read_text(encoding="utf-8") == "Next topic"
    assert runner.read_note(bad).startswith("Skipped")


def test_pop_topic():
    assert runner.TOPICS == pipeline.ROOT / "topics.txt"
    f = Path(tempfile.mkdtemp()) / "topics.txt"
    f.write_text("First\n\n Second \n", encoding="utf-8")
    assert runner.pop_topic(f) == "First"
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


def test_advance_logs_progress():
    import tempfile
    job = Path(tempfile.mkdtemp())
    set_status(job, "drafted")
    (job / "topic.txt").write_text("t", encoding="utf-8")
    orig, runner.p.write_script = runner.p.write_script, lambda topic: "Once."
    try:
        runner.advance(job)
    finally:
        runner.p.write_script = orig
    text = " | ".join(runner.read_log(job))
    assert "Writing script" in text and "Script ready" in text


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
