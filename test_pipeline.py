import json, os
from datetime import date
from pathlib import Path

from pipeline import *


def test_slugify():
    assert slugify("Who, or What, Lives Here?") == "who-or-what-lives-here"
    assert slugify("!!!") == "untitled"
    s = slugify("a" * 100)
    assert len(s) <= 40 and not s.endswith("-")


def test_job_status():
    import tempfile, pipeline
    with tempfile.TemporaryDirectory() as d:
        pipeline.JOBS = Path(d)
        j1 = new_job("The Lost Ship", date(2026, 10, 23))
        j2 = new_job("The Lost Ship", date(2026, 10, 23))
        assert j1.name == "2026-10-23-the-lost-ship" and j2.name.endswith("-2")
        assert get_status(j1) == "drafted"
        set_status(j1, "script_ok"); assert get_status(j1) == "script_ok"
        try: set_status(j1, "bogus"); assert False
        except ValueError: pass


GOOD = {"title": "T", "hashtags": ["a", "b"],
        "scenes": [{"narration": f"n{i}", "image_prompt": f"p{i}"} for i in range(6)]}


def test_parse_scenes():
    assert parse_scenes(json.dumps(GOOD))["title"] == "T"
    fenced = "```json\n" + json.dumps(GOOD) + "\n```"
    assert len(parse_scenes(fenced)["scenes"]) == 6
    for bad in ["not json", json.dumps({**GOOD, "scenes": GOOD["scenes"][:5]}),
                json.dumps({**GOOD, "scenes": GOOD["scenes"] * 2}),
                json.dumps({**GOOD, "scenes": [{"narration": "", "image_prompt": "p"}] * 6})]:
        try: parse_scenes(bad); assert False, bad
        except ValueError: pass


def test_image_ext():
    from tools.gen_images import image_ext
    assert image_ext(b"\x89PNG\r\n\x1a\n...") == ".png"
    assert image_ext(b"\xff\xd8\xff\xe0...") == ".jpg"
    try: image_ext(b"GIF89a"); assert False
    except ValueError: pass


def test_todo():
    from tools.gen_images import todo
    assert todo(8, {1, 2, 3}, None) == [4, 5, 6, 7, 8]
    assert todo(8, {1, 2, 3, 4, 5, 6, 7, 8}, None) == []
    assert todo(8, set(range(1, 9)), {3, 5, 99}) == [3, 5]


def test_is_quota():
    from tools.gen_images import is_quota
    assert is_quota(429, "")
    assert is_quota(400, '{"errors":[{"message":"daily free allocation exceeded"}]}')
    assert not is_quota(200, '{"result":{"image":"abcQuOtAxyz"}}')
    assert not is_quota(500, "internal error")


def test_render_args_spaces():
    job = Path(r"C:\Users\Gaming PC\jobs\2026-10-23-x")
    imgs = [job / "scenes" / "01.png", job / "scenes" / "02.jpg"]
    os.environ["MPT_EXE"] = r"C:\Users\Gaming PC\.mpt-venv\Scripts\mpt.exe"
    os.environ["BGM_FILE"] = ""
    a = build_render_args(job, imgs, 7, "tid", "Once, a keeper said \"no\".")
    assert a[a.index("--video-script") + 1] == "Once, a keeper said \"no\"."
    assert a[0] == os.environ["MPT_EXE"] and a[1] == "cli"
    assert a[a.index("--video-materials") + 1] == ",".join(str(p) for p in imgs)
    assert a[a.index("--custom-audio-file") + 1] == str(job / "narration.wav")
    assert a[a.index("--video-clip-duration") + 1] == "7"
    assert a[a.index("--bgm-type") + 1] == "none"
    assert a[a.index("--video-aspect") + 1] == "9:16"  # mpt 1.3.9 rejects "portrait"


def test_scene_durations():
    d = scene_durations(["short one", "a much longer scene narration line"], 10.0)
    assert abs(sum(d) - (10.0 + TAIL_PAD)) < 1e-9  # pad keeps mpt from looping clip 1 at the end
    assert d[1] > d[0] > 0


def test_image_clip():
    import subprocess, tempfile
    d = Path(tempfile.mkdtemp())
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=red:s=72x128",
                    "-frames:v", "1", str(d / "01.png")], check=True)
    image_clip(d / "01.png", 2.4, d / "01.mp4")
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                            "stream=width,height,duration", "-of", "csv=p=0", str(d / "01.mp4")],
                           capture_output=True, text=True, check=True).stdout.strip().split(",")
    assert probe[:2] == ["1080", "1920"] and abs(float(probe[2]) - 2.4) < 0.1, probe


def test_caption():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "scenes.json").write_text(json.dumps(GOOD))
        c = caption(Path(d))
        assert c.startswith("T\n\n#a #b") and c.endswith("Voice: Kyutai Pocket TTS (CC-BY-4.0)")


def test_next_action():
    import tempfile

    def job_with(status, scenes=False, images=0):
        job = Path(tempfile.mkdtemp())
        set_status(job, status)
        if scenes:
            (job / "scenes.json").write_text(json.dumps(GOOD))
        (job / "scenes").mkdir()
        for n in range(1, images + 1):
            (job / "scenes" / f"{n:02d}.png").write_bytes(b"x")
        return job

    assert next_action(job_with("drafted")) == "await_script"
    assert next_action(job_with("script_ok")) == "make_scenes"
    assert next_action(job_with("script_ok", scenes=True, images=3)) == "make_images"
    assert next_action(job_with("script_ok", scenes=True, images=6)) == "await_images"
    assert next_action(job_with("images_ok", scenes=True, images=6)) == "render"
    assert next_action(job_with("rendered")) == "await_post"
    assert next_action(job_with("done")) == "none"
    assert next_action(job_with("rejected")) == "none"


def test_callback_fits():
    from bot import cb
    longest = "2026-10-23-" + "a" * 40 + "-99"
    for action in ("ok", "edit", "no", "regen", "prompt", "imgs_ok", "done"):
        assert len(cb(action, longest, 8).encode()) <= 64


def test_stale_buttons_ignored():
    from bot import allowed
    assert allowed("ok", "drafted") and not allowed("ok", "images_ok")
    assert allowed("imgs_ok", "script_ok") and not allowed("imgs_ok", "rendered")
    assert allowed("done", "rendered") and not allowed("done", "script_ok")
    assert not allowed("no", "done") and not allowed("regen", "drafted")


def test_pop_topic():
    import tempfile
    from bot import pop_topic
    f = Path(tempfile.mkdtemp()) / "topics.txt"
    f.write_text("First\n\n Second \n", encoding="utf-8")
    assert pop_topic(f) == "First"
    assert pop_topic(f) == "Second"
    assert pop_topic(f) is None
    assert pop_topic(f.with_name("missing.txt")) is None


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat, text, **kw):
        self.sent.append(text)


def test_advance_skips_busy_job():
    import asyncio, tempfile, bot
    job = Path(tempfile.mkdtemp())
    set_status(job, "drafted")
    (job / "script.txt").write_text("s")
    fake = FakeBot()
    bot.BUSY.add(job.name)
    try:
        asyncio.run(bot.advance(fake, job))
    finally:
        bot.BUSY.discard(job.name)
    assert fake.sent == []
    asyncio.run(bot.advance(fake, job))
    assert len(fake.sent) == 1 and job.name not in bot.BUSY


def test_reject_during_render_wins():
    import asyncio, tempfile, bot
    job = Path(tempfile.mkdtemp())
    set_status(job, "images_ok")
    orig = bot.p.render
    bot.p.render = lambda j: set_status(j, "rejected")  # user taps Reject mid-render
    try:
        asyncio.run(bot.advance(FakeBot(), job))
    finally:
        bot.p.render = orig
    assert get_status(job) == "rejected"


def test_button_runs_in_background():
    import asyncio, tempfile, types, bot, pipeline
    pipeline.JOBS = Path(tempfile.mkdtemp())
    job = new_job("bg test")
    created = []

    class Query:
        data = bot.cb("ok", job.name)
        async def answer(self, *a, **k): pass

    ctx = types.SimpleNamespace(bot=FakeBot(), user_data={}, application=types.SimpleNamespace(
        create_task=lambda coro: (created.append(coro), coro.close())))
    asyncio.run(bot.on_button(types.SimpleNamespace(callback_query=Query()), ctx))
    assert get_status(job) == "script_ok" and len(created) == 1


def test_regen_reports_quota():
    import asyncio, tempfile, bot
    def boom(*a, **k): raise QuotaError("Cloudflare Workers AI free allocation used up")
    orig, bot.gen_images = bot.gen_images, boom
    fake = FakeBot()
    try:
        asyncio.run(bot.regen_scene(fake, Path(tempfile.mkdtemp()), 2))
    finally:
        bot.gen_images = orig
    assert any("quota" in m.lower() for m in fake.sent)


def test_daily_survives_bad_job():
    import asyncio, tempfile, types, bot, pipeline
    pipeline.JOBS = Path(tempfile.mkdtemp())
    bad = new_job("bad")
    set_status(bad, "script_ok")
    (bad / "scenes.json").write_text("{corrupt")
    topics = pipeline.JOBS / "topics.txt"
    topics.write_text("Next topic\n")
    started = []
    async def fake_start(b, topic): started.append(topic)
    orig = (bot.TOPICS, bot.start_topic)
    bot.TOPICS, bot.start_topic = topics, fake_start
    try:
        asyncio.run(bot.daily(types.SimpleNamespace(bot=FakeBot())))
    finally:
        bot.TOPICS, bot.start_topic = orig
    assert started == ["Next topic"]


def test_split_scenes_rejects_rewritten_script():
    import pipeline
    script = " ".join(f"word{i}" for i in range(60))

    def reply(text):
        w = text.split()
        parts = [w[i * 10:(i + 1) * 10] for i in range(6)]
        return json.dumps({"title": "T", "hashtags": ["a"],
                           "scenes": [{"narration": " ".join(p), "image_prompt": "p"} for p in parts]})

    orig = pipeline.gemini
    try:
        replies = [reply(" ".join(f"other{i}" for i in range(60))), reply(script)]
        pipeline.gemini = lambda prompt, json_mode=False: replies.pop(0)
        assert narration_words(split_scenes(script)) == narration_words({"scenes": [{"narration": script}]})
        replies = [reply(" ".join(f"other{i}" for i in range(60)))] * 2
        try: split_scenes(script); assert False
        except ValueError: pass
    finally:
        pipeline.gemini = orig


def test_start_replies():
    import asyncio, types, bot
    replies = []
    async def reply_text(text, **k): replies.append(text)
    update = types.SimpleNamespace(effective_message=types.SimpleNamespace(reply_text=reply_text))
    asyncio.run(bot.cmd_start(update, None))
    assert replies and "/new" in replies[0]


def test_upload_timeouts():
    from bot import build_app
    request = build_app("1:a").bot.request
    assert request.read_timeout >= 60 and request._media_write_timeout >= 300


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
