import io, json, os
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


def test_run_cmd_output():
    import sys, pipeline
    r = pipeline.run_cmd([sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"],
                         text=True)
    assert r.returncode == 3 and r.stdout.strip() == "out" and r.stderr.strip() == "err"


def test_run_cmd_cancel_kills_tree():
    # mpt.exe is a launcher: killing only it would leave python and ffmpeg rendering in the background.
    import sys, tempfile, time, pipeline
    beat = Path(tempfile.mkdtemp()) / "beat"
    child = f"import time\nwhile True:\n    open({str(beat)!r}, 'a').write('.')\n    time.sleep(0.05)"
    parent = f"import subprocess, sys\nsubprocess.run([sys.executable, '-c', {child!r}])"
    t0 = time.time()
    try:
        pipeline.run_cmd([sys.executable, "-c", parent], cancelled=lambda: beat.exists() and time.time() - t0 > 1)
        assert False, "not cancelled"
    except pipeline.Cancelled:
        pass
    size = beat.stat().st_size
    time.sleep(0.5)
    assert beat.stat().st_size == size, "grandchild still running"
    assert time.time() - t0 < 10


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
    from pipeline import image_ext
    assert image_ext(b"\x89PNG\r\n\x1a\n...") == ".png"
    assert image_ext(b"\xff\xd8\xff\xe0...") == ".jpg"
    try: image_ext(b"GIF89a"); assert False
    except ValueError: pass


def test_todo():
    from pipeline import todo
    assert todo(8, {1, 2, 3}, None) == [4, 5, 6, 7, 8]
    assert todo(8, {1, 2, 3, 4, 5, 6, 7, 8}, None) == []
    assert todo(8, set(range(1, 9)), {3, 5, 99}) == [3, 5]


def test_is_quota():
    from pipeline import is_quota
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
        c = caption(Path(d))  # older jobs have no caption line: the title stands in
        assert c.startswith("T\n\n#a #b") and c.endswith("Voice: Kyutai Pocket TTS (CC-BY-4.0)")
        (Path(d) / "scenes.json").write_text(json.dumps({**GOOD, "caption": "Three men vanished. Nobody knows why."}))
        assert caption(Path(d)) == f"Three men vanished. Nobody knows why.\n\n#a #b\n\n{CREDIT}"
        assert post_title(Path(d)) == "T"
    assert parse_scenes(json.dumps({**GOOD, "caption": " Hook. "}))["caption"] == "Hook."
    assert parse_scenes(json.dumps({**GOOD, "caption": 5}))["caption"] == ""


def test_suggest_topics():
    import pipeline
    prompts, checked = [], []
    t = lambda topic, wiki, viral=50: {"topic": topic, "wikipedia": wiki, "viral": viral}
    reply = "```json\n" + json.dumps([
        t("The ghost ship found drifting with no crew", "Mary Celeste"),  # same story as an avoid line, reworded
        t(" Dyatlov Pass incident: nine hikers died in the Urals ", "Dyatlov Pass incident", "high"),  # bad score
        t("An invented disappearance", "Made Up Person", 99),  # no such article: dropped
        "junk", t("", "Empty"), t("x" * 120, "X Article"), t("Line\nbreak", "L"), t("Pipe", "A|B"),
        t("Hikers who died in a snowy pass", "Dyatlov pass incident"),  # same article twice in one reply
        t("A low hum only some people hear", "Taos Hum", 104.6),  # title missing from the line: it gets prefixed
        t("Tunguska event: a blast flattened a forest", "Tunguska event", 70),
        t("Bermuda Triangle: ships and planes vanish", "Bermuda Triangle", 88)]) + "\n```"
    orig = (pipeline.gemini, pipeline.wikipedia_titles)
    pipeline.gemini = lambda prompt, json_mode=False: (prompts.append(prompt), reply)[1]
    pipeline.wikipedia_titles = lambda titles: (checked.append(titles), set(titles) - {"Made Up Person"})[1]
    try:
        got = suggest_topics(["The ship found sailing with no crew: the Mary Celeste", "Old one"], n=3)
    finally:
        pipeline.gemini, pipeline.wikipedia_titles = orig
    # highest estimated virality first; unscored topics last
    assert got == ["Taos Hum: A low hum only some people hear [100% viral]",
                   "Bermuda Triangle: ships and planes vanish [88% viral]",
                   "Tunguska event: a blast flattened a forest [70% viral]"]
    assert checked == [["Dyatlov Pass incident", "Made Up Person", "Taos Hum", "Tunguska event", "Bermuda Triangle"]]
    assert "- Old one" in prompts[0] and "6 topics" in prompts[0] and "no dates or numbers" in prompts[0]
    assert '"viral"' in prompts[0]


def test_suggest_topics_replaces_short_title():
    import pipeline
    reply = json.dumps([{"topic": "Bannack: A ghost town ruled by its own sheriff", "wikipedia": "Bannack, Montana"}])
    orig = (pipeline.gemini, pipeline.wikipedia_titles)
    pipeline.gemini = lambda prompt, json_mode=False: reply
    pipeline.wikipedia_titles = lambda titles: set(titles)
    try:
        assert suggest_topics([]) == ["Bannack, Montana: A ghost town ruled by its own sheriff"]
    finally:
        pipeline.gemini, pipeline.wikipedia_titles = orig


def test_wikipedia_titles_follows_redirects():
    import pipeline
    reply = {"query": {"normalized": [{"from": "somerton man", "to": "Somerton man"}],
                       "redirects": [{"from": "Somerton man", "to": "Tamam Shud case"}],
                       "pages": {"1": {"title": "Tamam Shud case"}, "-1": {"title": "Made Up Person", "missing": ""}}}}
    class Resp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): pass
    seen = []
    orig = pipeline.urllib.request.urlopen
    pipeline.urllib.request.urlopen = lambda req, timeout=None: (seen.append(req), Resp(json.dumps(reply).encode()))[1]
    try:
        assert pipeline.wikipedia_titles(["somerton man", "Made Up Person"]) == {"somerton man"}
        assert pipeline.wikipedia_titles([]) == set() and len(seen) == 1
    finally:
        pipeline.urllib.request.urlopen = orig
    assert seen[0].full_url.startswith("https://en.wikipedia.org/w/api.php?") and seen[0].get_header("User-agent")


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


def test_clip_job_actions():
    import tempfile, pipeline
    orig = pipeline.JOBS
    try:
        pipeline.JOBS = Path(tempfile.mkdtemp())
        job = new_job("A talk", date(2026, 10, 24), status="clipping")
        assert job.name == "2026-10-24-a-talk" and get_status(job) == "clipping"
        assert next_action(job) == "transcribe"
        (job / "transcript.json").write_text("{}")
        assert next_action(job) == "pick_moments"
        (job / "moments.json").write_text("{}")
        assert next_action(job) == "cut_clips"
        set_status(job, "clips_ready")
        assert next_action(job) == "await_clips"
    finally:
        pipeline.JOBS = orig


def test_hashtags():
    assert hashtags(["fun", "#wow", "two words", " ", "#"]) == "#fun #wow #twowords"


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


def test_chiptune():
    from tools.chiptune import SR, render
    a = render(seed=1, bpm=120, sections=1)
    assert abs(len(a) / SR - 8 * 4 * 60 / 120) < 0.01  # 8 bars of 4 beats
    assert 0.3 < abs(a).max() <= 1.0  # audible, no clipping
    assert (render(seed=1, bpm=120, sections=1) == a).all()  # same seed, same tune
    assert not (render(seed=2, bpm=120, sections=1) == a).all()


def _fake_gemini(behaviors):
    """urlopen stand-in: behaviors maps model name -> exception or reply text; records models tried."""
    import io, urllib.error
    tried = []
    def urlopen(req, timeout=None):
        model = req.full_url.split("/models/")[1].split(":")[0]
        tried.append(model)
        b = behaviors[model]
        if isinstance(b, BaseException):
            raise b
        return io.BytesIO(json.dumps({"candidates": [{"content": {"parts": [{"text": b}]}}]}).encode())
    return urlopen, tried


def test_gemini_falls_back_when_overloaded():
    import urllib.error, pipeline
    os.environ.update(GEMINI_API_KEY="k", GEMINI_MODEL="main", GEMINI_FALLBACK_MODEL="lite")
    busy = urllib.error.HTTPError("u", 503, "high demand", {}, None)
    orig = pipeline.urllib.request.urlopen
    try:
        for failure in (busy, TimeoutError("The read operation timed out")):
            pipeline.urllib.request.urlopen, tried = _fake_gemini({"main": failure, "lite": "hello"})
            assert gemini("hi") == "hello" and tried == ["main", "lite"]
        quota = urllib.error.HTTPError("u", 429, "quota", {}, None)
        pipeline.urllib.request.urlopen, tried = _fake_gemini({"main": quota, "lite": quota})
        try: gemini("hi"); assert False
        except QuotaError: pass
    finally:
        pipeline.urllib.request.urlopen = orig
        for k in ("GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_FALLBACK_MODEL"):
            os.environ.pop(k, None)


def test_gen_images_reports_each_image():
    import tempfile, pipeline as g
    d = Path(tempfile.mkdtemp())
    (d / "scenes.json").write_text(json.dumps({**GOOD, "scenes": GOOD["scenes"][:2]}))
    orig, g.cf_image = g.cf_image, lambda prompt, ref: bytes([0x89]) + b"PNG fake"
    calls = []
    try:
        g.gen_images(d / "scenes.json", on_image=lambda done, total, n: calls.append((done, total, n)))
    finally:
        g.cf_image = orig
    assert [c[:2] for c in calls] == [(1, 2), (2, 2)] and {c[2] for c in calls} == {1, 2}  # completion order


def _overlap(seconds):
    """Stand-in for a slow call: returns (fn, peak, called); fn(key) sleeps seconds(key), peak[0] is the most at once."""
    import threading, time
    lock, active, peak, called = threading.Lock(), [0], [0], []
    def fn(key):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
            called.append(key)
        time.sleep(seconds(key))
        with lock:
            active[0] -= 1
    return fn, peak, called


def _image_job(count):
    import tempfile
    d = Path(tempfile.mkdtemp())
    (d / "scenes.json").write_text(json.dumps({**GOOD, "scenes": (GOOD["scenes"] * 2)[:count]}))
    return d


def test_gen_images_in_parallel():
    import pipeline as g
    d, calls = _image_job(8), []
    slow, peak, called = _overlap(lambda n: 0.1)
    orig, g.cf_image = g.cf_image, lambda prompt, ref: slow(prompt) or b"\x89PNG fake"
    try:
        g.gen_images(d / "scenes.json", on_image=lambda done, total, n: calls.append((done, total, n)))
    finally:
        g.cf_image = orig
    assert peak[0] == 4, peak  # 4 at once, no more
    assert [c[:2] for c in calls] == [(k, 8) for k in range(1, 9)] and sorted(c[2] for c in calls) == list(range(1, 9))
    assert [p.name for p in scene_images(d)] == [f"{n:02d}.png" for n in range(1, 9)]


def test_gen_images_stops_after_failure():
    # The first error or Cancel starts no new image, but images already paid for still finish and are saved.
    import pipeline as g
    scene = lambda prompt: int(prompt[-1]) + 1  # prompts end p0..p5
    def fake(fail_on, prompt):
        slow(scene(prompt))
        if scene(prompt) == fail_on:
            raise QuotaError("Cloudflare Workers AI free allocation used up")
        return b"\x89PNG fake"
    orig = g.cf_image
    try:
        d = _image_job(6)
        slow, peak, called = _overlap(lambda n: 0.05 if n == 2 else 0.3)
        g.cf_image = lambda prompt, ref: fake(2, prompt)
        try: g.gen_images(d / "scenes.json"); assert False
        except QuotaError: pass
        assert sorted(called) == [1, 2, 3, 4], called
        assert [int(p.stem) for p in scene_images(d)] == [1, 3, 4]
        d = _image_job(6)
        slow, peak, called = _overlap(lambda n: 0.05 if n == 1 else 0.3)
        g.cf_image = lambda prompt, ref: fake(None, prompt)
        def cancel(done, total, n): raise Cancelled("cancelled")  # runner's say() when Cancel was pressed
        try: g.gen_images(d / "scenes.json", on_image=cancel); assert False
        except Cancelled: pass
        assert len(called) <= 5, called  # 1-4 running, maybe 5 grabbed as 1 finished
        assert sorted(int(p.stem) for p in scene_images(d)) == sorted(called)
    finally:
        g.cf_image = orig


def test_narrate_one_at_a_time_through_temp_file():
    # Early narration (while images generate) and the render's may overlap: the shared TTS model runs one at a time,
    # a second call for the same job reuses the first one's file, and the render never sees a half-written file.
    import tempfile, threading, numpy, scipy.io.wavfile, pipeline
    slow, peak, called = _overlap(lambda text: 0.2)
    class Audio:
        def is_floating_point(self): return False
        def numpy(self): return numpy.zeros(2400, dtype=numpy.int16)
    class Model:
        sample_rate = 24000
        def generate_audio(self, voice, text): return slow(text) or Audio()
    jobs = [Path(tempfile.mkdtemp()) for _ in range(2)]
    for j in jobs:
        (j / "scenes.json").write_text(json.dumps(GOOD))
    written, write = [], scipy.io.wavfile.write
    orig, pipeline._tts = pipeline._tts, (Model(), "voice")
    scipy.io.wavfile.write = lambda f, rate, data: (written.append(Path(f).name), write(f, rate, data))
    try:
        threads = [threading.Thread(target=pipeline.narrate, args=(j,)) for j in jobs * 2]
        for t in threads: t.start()
        for t in threads: t.join(5)
    finally:
        pipeline._tts, scipy.io.wavfile.write = orig, write
    assert peak[0] == 1 and len(called) == 2, (peak, called)
    assert "narration.wav" not in written and len(written) == 2
    for j in jobs:
        assert abs(wav_seconds(j / "narration.wav") - 0.1) < 1e-9 and sorted(f.name for f in j.iterdir()) == [
            "narration.wav", "scenes.json"]


def test_render_zoom_clips_in_parallel():
    import tempfile, wave, pipeline
    job = Path(tempfile.mkdtemp())
    (job / "scenes.json").write_text(json.dumps(GOOD))
    (job / "scenes").mkdir()
    for n in range(1, 7):
        (job / "scenes" / f"{n:02d}.png").write_bytes(b"png")
    with wave.open(str(job / "narration.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\0\0" * 8000 * 6)
    class Stop(Exception): pass
    got, steps = [], []
    def args(j, clips, *a):
        got.extend(clips)
        raise Stop  # stands in for MoneyPrinterTurbo
    def cancel_at_first(text):
        if text.startswith("Zoom clip 1/"):
            raise Cancelled("cancelled")
    orig = (pipeline.image_clip, pipeline.build_render_args, os.environ.get("MPT_HOME"))
    os.environ["MPT_HOME"] = "mpt_home"
    pipeline.build_render_args = args
    try:
        slow, peak, made = _overlap(lambda image: 0.1)
        pipeline.image_clip = lambda image, seconds, out: slow(image.stem)
        try: pipeline.render(job, on_step=steps.append); assert False
        except Stop: pass
        assert peak[0] == 3, peak
        assert got == [job / "clips" / f"{n:02d}.mp4" for n in range(1, 7)]  # scene order, whatever finished first
        assert "Making 6 zoom clips…" in steps
        assert [s for s in steps if s.startswith("Zoom clip")] == [f"Zoom clip {k}/6 done" for k in range(1, 7)]
        slow, peak, made = _overlap(lambda image: 0.05 if image == "01" else 0.3)
        pipeline.image_clip = lambda image, seconds, out: slow(image.stem)
        try: pipeline.render(job, on_step=cancel_at_first); assert False
        except Cancelled: pass
        assert len(made) <= 4, made  # queued clips never start
    finally:
        pipeline.image_clip, pipeline.build_render_args = orig[:2]
        if orig[2] is None: os.environ.pop("MPT_HOME", None)
        else: os.environ["MPT_HOME"] = orig[2]


def test_title_checks():
    from pipeline import title_checks
    good = title_checks("Flannan Isles: three keepers vanished in 1900")
    assert all(ok for ok, _ in good) and good[0][1].startswith("45 characters"), good
    assert [ok for ok, _ in title_checks("The lake that swallowed a village")] == [True, False, True, True]  # no name
    loud = title_checks("This INSANE ghost ship is AMAZING and SO creepy, the best one you will ever hear of")
    assert [ok for ok, _ in loud] == [False, False, False, False]
    assert "amazing, best, insane" in loud[2][1] and "INSANE AMAZING SO" in loud[3][1]


def test_prompts_target_tier1_viewers():
    # US/tier-1 viewers earn the highest ad rates: every prompt that writes viewer-facing text aims at them.
    script = SCRIPT_PROMPT.format(topic="x", hook="h")
    assert "American English" in script and "United States" in script
    assert "United States" in TOPICS_PROMPT and "United States" in SCENES_PROMPT


def test_prompts_keep_ads_on():
    # Graphic detail, profanity and the like cost a video its ads (advertiser-friendly guidelines).
    script = SCRIPT_PROMPT.format(topic="x", hook="a warning")
    assert "graphic detail" in script and "profanity" in script and "shaped as a warning" in script
    assert "gore" in SCENES_PROMPT and "logos" in SCENES_PROMPT and "suicide" in TOPICS_PROMPT


def test_script_hooks_vary():
    # The same opening on every video reads as mass-produced (YouTube's inauthentic content policy).
    import pipeline, random
    seen, orig = [], pipeline.gemini
    pipeline.gemini = lambda prompt, json_mode=False: seen.append(prompt) or " Story. "
    random.seed(1)
    try:
        assert all(pipeline.write_script("x") == "Story." for _ in range(60))
    finally:
        pipeline.gemini = orig
    assert {h for h in pipeline.HOOKS for s in seen if f"shaped as {h}." in s} == set(pipeline.HOOKS)


def test_ad_flags():
    from pipeline import ad_flags
    assert ad_flags("Nine hikers died on Dyatlov Pass. Their tent in Sussex was cut open; a heroine's method.") == []
    assert ad_flags("Blood soaked the floor. The corpse was MUTILATED, blood dried, and he killed himself.") == [
        "blood", "corpse", "mutilated", "killed himself"]


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
