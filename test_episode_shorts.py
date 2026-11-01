import contextlib, json, os, re, tempfile
from pathlib import Path

import channels
import episode
import episode_shorts as es
import pipeline
import runner
import series
import skit_video as sv
from test_episode import LANTERN, SKITS, lantern_season, raw, skit_season
from test_skit_video import wav

LINE_S = 3.0  # every fixture line's voice: k lines last 3k + 0.15(k - 1) s, so 10 to 14 lines make 30-45 s


def episode_fixture(lantern: bool = True, **over) -> dict:
    """test_episode's episode 3: a cold open (lines 0-1), 5 chapters of 21 lines (chapter c: 21c - 19 .. 21c + 1, its
    reveal on 21c), then the closing (from 107)."""
    return episode.parse_episode(raw(lantern, **over), "shorts" if lantern else "skit", LANTERN if lantern else SKITS)


def picked(*ranges) -> str:
    """Gemini's reply, the ranges as the prompt numbers lines (from 1)."""
    return json.dumps({"moments": [{"first": a + 1, "last": b + 1} for a, b in ranges] + [{"first": "x"}]})


def test_pick_moments():
    closing = [{"say": f"Subscribe line {i}, and watch Episode 4.", "face": "scared", "where": "TNT area"}
               for i in range(12)]
    ep = episode_fixture(closing=closing)  # a closing of 12 lines, 107-118
    times = sv.spans([LINE_S] * len(ep["lines"]))
    reply = picked((3, 14),  # chapter 1, 12 lines (37.6 s), before its reveal (21): kept
                   (10, 20),  # overlaps the first: dropped
                   (23, 40),  # 18 lines, 56 s: too long
                   (107, 118),  # the closing: dropped
                   (52, 63),  # chapter 3 up to its reveal (63): dropped
                   (17, 28),  # chapter 1 into chapter 2, past chapter 1's reveal: dropped
                   (45, 56), (66, 77),  # chapters 3 and 4: kept
                   (87, 98))  # chapter 5, valid but a fourth
    prompts, orig = [], pipeline.gemini
    pipeline.gemini = lambda prompt, json_mode=False, images=(): prompts.append(prompt) or reply
    try:
        assert es.pick_moments(ep, times) == [(3, 14), (45, 56), (66, 77)]
        pipeline.gemini = lambda prompt, json_mode=False, images=(): picked((3, 5), (3, 14))  # 3 lines: too short
        assert es.pick_moments(ep, times) == [(3, 14)]
    finally:
        pipeline.gemini = orig
    assert ep["lines"][3]["say"] in prompts[0] and "Subscribe line 3" not in prompts[0]  # the closing isn't offered


def posts(count: int) -> str:
    """Gemini's reply to the posts prompt for count moments, all in one."""
    return json.dumps({"posts": [{"title": "Mothman Legend: what stood behind you?", "description": "You are not alone.",
                                  "tags": ["LanternTales", "mothman", "cryptid"], "thumb": "Behind You",
                                  "comment": "Would you  turn around?"}] * count})


@contextlib.contextmanager
def made_episode(lantern: bool = True):
    """A rendered episode 3 in temporary jobs and seasons folders, with each line's voice (distinct bytes) and the
    season's pictures as the 16:9 render leaves them (with its cover and soft copies). Gemini picks chapter 1's
    3-14 (line 5 shows the red eyes) and chapter 3's 45-56; runner.start only records. Yields (job, folder, started)."""
    key, tmp = ("lantern" if lantern else "skits"), Path(tempfile.mkdtemp())
    season = {k: v for k, v in (lantern_season() if lantern else skit_season()).items() if k != "source_text"}
    folder = tmp / key / "seasons" / pipeline.slugify(season["title"])
    series.save(folder, season)
    place = "TNT area" if lantern else "kitchen"
    for sub, name in (("backgrounds", place), ("props", "red eyes")):
        (folder / sub).mkdir()
        for end in (".png", ".cover.png", ".soft.png"):
            (folder / sub / f"{pipeline.slugify(name)}{end}").write_bytes(f"{name}{end}".encode())
    orig = (pipeline.JOBS, series.seasons_dir, pipeline.gemini, runner.start, pipeline.draw)
    pipeline.JOBS, series.seasons_dir = tmp / "jobs", lambda k: tmp / k / "seasons"
    started = []
    runner.start = lambda fn, *args: started.append((fn, *args))

    def draw(*args, **kw):  # every picture is the season's, copied: none is drawn (no graphics card, no Cloudflare)
        raise AssertionError("a picture was drawn")
    pipeline.draw = draw

    def gemini(prompt, json_mode=False, images=()):
        if "Pick the moments" in prompt:
            return picked((3, 14), (45, 56))
        return posts(len(re.findall(r"^Moment \d+:$", prompt, re.M)))
    pipeline.gemini = gemini
    try:
        job = pipeline.new_job(f"{season['title']} Ep. 3", channel=key, status="rendered")
        (job / "episode.json").write_text(json.dumps({"season": folder.name, "n": 3}), encoding="utf-8")
        ep = episode_fixture(lantern)
        ep["lines"][5]["show"] = "red eyes"
        (job / episode.SCRIPT).write_text(json.dumps(ep), encoding="utf-8")
        series.record(folder, 3, job, ep["day_range"], ep["summary"])  # rendered: in the story so far
        (job / "lines").mkdir()
        for i in range(len(ep["lines"])):
            wav(job / "lines" / f"{i + 1:02d}.wav", (LINE_S, 0.1 + i / 1000), rate=8000)
        yield job, folder, started
    finally:
        pipeline.JOBS, series.seasons_dir, pipeline.gemini, runner.start, pipeline.draw = orig


def test_make_shorts_jobs():
    for lantern in (True, False):
        with made_episode(lantern) as (job, folder, started):
            ep = json.loads((job / episode.SCRIPT).read_text(encoding="utf-8"))
            (job / "lines" / "engine.txt").write_text("chatterbox", encoding="utf-8")  # whose voices they are
            shorts = es.make_shorts(job)
            assert len(shorts) == 2 and started == [(runner.advance, s) for s in shorts]
            for short, (first, last) in zip(shorts, [(3, 14), (45, 56)]):
                assert pipeline.get_status(short) == "script_ok"
                assert (short / "channel.txt").exists() != lantern  # the episode's channel
                assert channels.job_channel(short) == channels.job_channel(job)
                title = series.load(folder)["title"]
                assert (short / "topic.txt").read_text(encoding="utf-8") == (
                    f"{title} Ep. 3: {ep['lines'][first]['say']}")
                assert json.loads((short / "from_episode.json").read_text(encoding="utf-8")) == {
                    "season": folder.name, "n": 3, "episode_job": job.name}
                data = json.loads((short / "skit.json").read_text(encoding="utf-8"))
                assert data["lines"] == ep["lines"][first:last + 1]  # "narrated" and "chapter" kept
                assert data["episode_label"] == f"Full episode: {title} Ep. 3"
                assert data["title"] == "Mothman Legend: what stood behind you?" and data["tags"][1] == "mothman"
                assert data["description"] == "You are not alone." and data["thumb"] == "Behind You"
                assert "comment" not in data and (short / "comment.txt").read_text(encoding="utf-8") == (
                    "Would you turn around?")  # its pinned comment, from the same request: its kit asks no Gemini
                wavs = sorted((short / "lines").glob("*.wav"))
                assert [w.name for w in wavs] == [f"{n:02d}.wav" for n in range(1, last - first + 2)]
                assert (short / "lines" / "engine.txt").read_text(encoding="utf-8") == "chatterbox"  # for the credits
                assert all(w.read_bytes() == (job / "lines" / f"{first + n:02d}.wav").read_bytes()
                           for n, w in enumerate(wavs, 1))
                place = pipeline.slugify(ep["lines"][first]["where"])
                assert [f.name for f in (short / "backgrounds").iterdir()] == [f"{place}.png"]  # never 16:9 covers
                assert (short / "backgrounds" / f"{place}.png").read_bytes() == (
                    folder / "backgrounds" / f"{place}.png").read_bytes()
                props = sorted(f.name for f in (short / "props").iterdir()) if (short / "props").exists() else []
                assert props == (["red-eyes.png"] if first == 3 or lantern else [])  # the inserts its lines show
                assert data["props"] == ({"red eyes": ep["props"]["red eyes"]} if first == 3 or lantern else {})
                assert set(data["locations"]) == {ep["lines"][first]["where"]}
                assert data["mood"] == ep["chapters"][ep["lines"][first]["chapter"] - 1]["mood"]  # its chapter's music
    with made_episode() as (job, folder, started):  # no moment fits: said, for the episode's log
        pipeline.gemini = lambda prompt, json_mode=False, images=(): picked((3, 5))
        try:
            es.make_shorts(job)
            raise AssertionError("no Shorts, and nothing said")
        except ValueError as e:
            assert "30-45 s" in str(e) and not started


def test_make_shorts_retry():
    # Two Gemini requests make every Short (the pick, then all the posts); the pick and each Short made are kept, so
    # after a quota error a Retry makes only the missing ones and never asks for the pick again.
    with made_episode() as (job, folder, started):
        asked, answers = [], [pipeline.QuotaError("Gemini free-tier quota hit")]

        def gemini(prompt, json_mode=False, images=()):
            asked.append("pick" if "Pick the moments" in prompt else "posts")
            if asked[-1] == "pick":
                return picked((3, 14), (45, 56))
            if answers and isinstance(answers[0], Exception):
                raise answers.pop(0)
            return posts(len(re.findall(r"^Moment \d+:$", prompt, re.M)))
        pipeline.gemini = gemini
        assert es.missing(job) and runner.stalled(job)  # rendered, its Shorts not made: Retry shows
        try:
            es.make_shorts(job)
            raise AssertionError("made Shorts without their posts")
        except pipeline.QuotaError:
            pass
        assert asked == ["pick", "posts"] and not started and es.missing(job) and runner.stalled(job)
        plan = json.loads((job / es.SHORTS).read_text(encoding="utf-8"))
        assert plan == {"moments": [[3, 14], [45, 56]], "made": {}}
        assert len(es.make_shorts(job)) == 2 and asked == ["pick", "posts", "posts"]  # no second pick
        assert not es.missing(job) and not runner.stalled(job) and len(started) == 2
        assert es.make_shorts(job) == [] and len(asked) == 3  # all made: nothing asked, nothing made again
        made = json.loads((job / es.SHORTS).read_text(encoding="utf-8"))["made"]
        assert sorted(made) == ["3-14", "45-56"] and all((pipeline.JOBS / name).exists() for name in made.values())
        del made["45-56"]  # one moment's Short lost (a crash before it was kept): only it is made, from one post
        (job / es.SHORTS).write_text(json.dumps({"moments": [[3, 14], [45, 56]], "made": made}), encoding="utf-8")
        prompts = []
        pipeline.gemini = lambda prompt, json_mode=False, images=(): prompts.append(prompt) or posts(1)
        (short,) = es.make_shorts(job)
        assert "Moment 1:" in prompts[0] and "Moment 2:" not in prompts[0]
        assert json.loads((short / "from_episode.json").read_text(encoding="utf-8"))["episode_job"] == job.name
        (job / es.SHORTS).write_text(json.dumps({"moments": [], "made": {}}), encoding="utf-8")
        assert not es.missing(job)  # Gemini found no moment: no Short is owed
        (job / es.SHORTS).unlink()
        pipeline.set_status(job, "rejected")  # rejected meanwhile: no Shorts are made of it, nothing asked
        prompts.clear()
        assert es.make_shorts(job) == [] and prompts == []


def test_reject_mid_build_rejects_the_short():
    # Rejected while a Short is being made (its voices copying): that Short is marked rejected, never started, and
    # no other is made.
    with made_episode() as (job, folder, started):
        copy = es.shutil.copyfile

        def reject_then_copy(src, dst):
            pipeline.set_status(job, "rejected")
            return copy(src, dst)
        es.shutil.copyfile = reject_then_copy
        try:
            assert es.make_shorts(job) == [] and started == []
        finally:
            es.shutil.copyfile = copy
        shorts = [j for j in runner.jobs() if (j / "from_episode.json").exists()]
        assert [pipeline.get_status(s) for s in shorts] == ["rejected"], shorts
        assert json.loads((job / es.SHORTS).read_text(encoding="utf-8"))["made"] == {}


def test_episode_short_uses_season_cast():
    with made_episode() as (job, folder, started):
        short = es.make_shorts(job)[0]
        got, orig, voice = [], runner._advance_skit, os.environ.get("VOICE_FILE")
        runner._advance_skit = lambda job, say, cast=None: got.append((job, cast))
        os.environ["VOICE_FILE"] = "narrator.wav"
        try:
            runner.advance(short)
            want = series.cast("lantern")
        finally:
            runner._advance_skit = orig
            os.environ.pop("VOICE_FILE") if voice is None else os.environ.__setitem__("VOICE_FILE", voice)
        assert got == [(short, want)] and want["You"] == (series.HERO, "narrator.wav")  # "You", the narrator


def test_episode_short_runs_to_rendered_as_made():
    # The skit path on a Lantern Short cut from an episode: nothing written or voiced again, its title and description
    # from skit.json with the Shorts' hashtags.
    from test_runner import skit_stubs
    with made_episode() as (job, folder, started), skit_stubs() as calls:
        pipeline.JOBS = job.parent  # skit_stubs' own temporary folder aside
        short = es.make_shorts(job)[0]
        os.environ.setdefault("VOICE_FILE", "narrator.wav")
        runner.advance(short)
        assert pipeline.get_status(short) == "rendered", runner.read_note(short)
        assert not [c for c in calls if c[0] in ("write", "speak")]
        assert ("render", [f"{n:02d}.wav" for n in range(1, 13)]) in calls
        assert pipeline.posted_title(short) == ("Mothman Legend: what stood behind you? #shorts #viralshorts #mothman "
                                                "#cryptid")
        assert (short / "caption.txt").read_text(encoding="utf-8").startswith("Mothman Legend: what stood behind you?")


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
