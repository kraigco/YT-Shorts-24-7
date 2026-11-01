import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import cairo

import episode_video as ev
import motion
import pipeline
import series
import skit_video as sv
from test_skit_video import CAST, wav

SEASON = {"title": "Survive the Mothman", "premise": "You spend November 1966 in Point Pleasant.",
          "episodes_planned": 8, "hero": ["You"],
          "creature": "a tall gray figure with folded wings and glowing red eyes", "source": "Mothman",
          "locations": {"TNT area": "abandoned concrete bunkers in a misty field at night"},
          "arc": ["..."] * 8, "episodes": [], "playlist_id": ""}


def png_bytes(size=(160, 90)) -> bytes:
    """A real little PNG, as pipeline.draw gives one."""
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, *size)
    ctx = cairo.Context(s)
    ctx.set_source_rgb(0.3, 0.4, 0.5)
    ctx.paint()
    buf = io.BytesIO()
    s.write_to_png(buf)
    return buf.getvalue()


def parts(starts: list[float], total: float) -> tuple[dict, list]:
    """An episode of one line per part (cold open, chapters DAY 9.., closing), each part starting at starts."""
    k = len(starts) - 2
    ep = {"chapters": [{"day": f"DAY {9 + c}", "title": f"Night {c + 1}", "mood": "eerie"} for c in range(k)],
          "lines": [{"who": "You", "say": "You hear it.", "chapter": c} for c in range(k + 2)]}
    return ep, [(a, b - 0.15) for a, b in zip(starts, starts[1:] + [total])]


def test_chapter_marks():
    ep, times = parts([0, 42, 130, 220, 330, 560], 580)
    assert ev.chapter_marks(ep, times) == [(0, "Cold open"), (42, "Day 9: Night 1"), (130, "Day 10: Night 2"),
                                           (220, "Day 11: Night 3"), (330, "Day 12: Night 4")]
    # under 10 s to the next: a mark merges into it, so YouTube still shows chapters and the first is at 0:00
    assert ev.chapter_marks(*parts([0, 5, 130, 220, 330, 560], 580)) == [
        (0, "Day 9: Night 1"), (130, "Day 10: Night 2"), (220, "Day 11: Night 3"), (330, "Day 12: Night 4")]
    assert ev.chapter_marks(*parts([0, 42, 130, 135, 330, 560], 580)) == [
        (0, "Cold open"), (42, "Day 9: Night 1"), (130, "Day 11: Night 3"), (330, "Day 12: Night 4")]
    assert ev.chapter_marks(*parts([0, 42, 130, 220, 572, 576], 580)) == [  # the last, 8 s from the end
        (0, "Cold open"), (42, "Day 9: Night 1"), (130, "Day 10: Night 2"), (220, "Day 11: Night 3")]
    assert ev.chapter_marks(*parts([0, 42, 560], 580)) == []  # two chapters: YouTube shows none, so none
    assert ev.chapter_marks(*parts([0, 5, 100, 560], 580)) == []  # two once merged


@contextlib.contextmanager
def stubbed(**fakes):
    """Each "module.name" fake (module: pipeline, series, motion) in place for the block, VOICE_FILE set."""
    mods = {"pipeline": pipeline, "series": series, "motion": motion}
    orig = {k: getattr(mods[k.split(".")[0]], k.split(".")[1]) for k in fakes}
    voice = os.environ.get("VOICE_FILE")
    os.environ["VOICE_FILE"] = "narrator.wav"
    for k, v in fakes.items():
        setattr(mods[k.split(".")[0]], k.split(".")[1], v)
    try:
        yield
    finally:
        for k, v in orig.items():
            setattr(mods[k.split(".")[0]], k.split(".")[1], v)
        if voice is None:
            os.environ.pop("VOICE_FILE")
        else:
            os.environ["VOICE_FILE"] = voice


def episode_job() -> tuple[Path, Path, dict, list[Path]]:
    """A Lantern episode job (Ep. 3, Day 9-10) with its voices: (job, season folder, ep, wavs)."""
    tmp = Path(tempfile.mkdtemp())
    folder, job = tmp / "seasons" / "survive-the-mothman", tmp / "jobs" / "survive-the-mothman-ep-3"
    series.save(folder, SEASON)
    (job / "lines").mkdir(parents=True)
    (job / "episode.json").write_text(json.dumps({"season": folder.name, "n": 3}), encoding="utf-8")
    says = ["Something is scratching at the cabin door.", "Day 9. The calls stopped at midnight.",
            "Day 10. Red eyes, high in the pines.", "Subscribe, and watch Episode 4."]
    lines = [{"who": "You", "say": s, "face": "scared", "tone": "normal", "do": "none", "sfx": "", "where": "TNT area",
              "show": "", "reveal": False, "chapter": c, "narrated": True} for c, s in enumerate(says)]
    ep = {"title": "The calls stopped", "thumb": "Red Eyes", "locations": {"TNT area": "bunkers"}, "props": {},
          "chapters": [{"day": "DAY 9", "title": "The Calls Stop", "mood": "eerie"},
                       {"day": "DAY 10", "title": "Red Eyes", "mood": "sad"}], "lines": lines}
    wavs = [wav(job / "lines" / f"{n:02d}.wav", (s, 0.0)) for n, s in enumerate((2.0, 2.5, 1.5, 3.0), 1)]
    return job, folder, ep, wavs


def test_cancel_kills_the_child():
    job, folder, ep, wavs = episode_job()
    images = {"TNT area": folder / "backgrounds" / "tnt-area.png"}
    calls, said, seen = [], [], {}

    def child(args, cancelled=None, **kw):  # skit_video --plain, killed half way: Cancel
        calls.append((args, kw))
        seen.update(json.loads((job / "plain.json").read_text(encoding="utf-8")))
        (job / "plain.mp4").write_bytes(b"half")
        (job / "mix.wav").write_bytes(b"half")  # the child's own half-made files
        raise pipeline.Cancelled("cancelled")
    (job / "motion").mkdir()  # an earlier attempt's
    with stubbed(**{"pipeline.run_cmd": child, "series.season_of": lambda j: (folder, SEASON)}):
        try:
            ev.render_episode(job, ep, "lantern", wavs, images, {}, said.append, lambda: True)
            assert False, "not cancelled"
        except pipeline.Cancelled:
            pass
    (args, kw), = calls
    assert args[0] == sys.executable and Path(args[1]).name == "skit_video.py" and args[2:] == ["--plain", str(job)]
    assert kw["env"]["SKIT_PROFILE"] == "landscape" and kw["cwd"] == pipeline.ROOT
    times = ev.timings(wavs, ep)
    assert seen["times"] == [list(t) for t in times] and seen["cast"] == "lantern"
    assert seen["chapters"] == [0.0, times[1][0], times[2][0], times[3][0]]  # cold open, 2 chapters, closing
    assert seen["moods"] == ["tense", "eerie", "sad", "mystery"]
    assert seen["end_at"] == max(0.0, times[-1][1] - 15)  # the end screen's start: the cast keeps right of it
    assert seen["images"] == {"TNT area": str(images["TNT area"])} and seen["wavs"] == [str(w) for w in wavs]
    assert seen["skit"]["lines"] == ep["lines"]
    left = sorted(p.name for p in job.iterdir())
    assert left == ["episode.json", "lines"], left  # the voices kept for Retry, the half-made files gone

    # Cancel during the motion graphics: no subtitles burned instead
    def plain(args, cancelled=None, **kw):
        calls.append((args, kw))
        (job / "plain.mp4").write_bytes(b"plain")
        return subprocess.CompletedProcess(args, 0, "", "")

    def project(folder, html, base):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "index.html").write_text(html, encoding="utf-8")
        return folder

    def cancel(folder, out, fps=30, cancelled=None, timeout=None):
        raise pipeline.Cancelled("cancelled")
    calls.clear()
    with stubbed(**{"pipeline.run_cmd": plain, "series.season_of": lambda j: (folder, SEASON),
                    "motion.ready": lambda: True, "motion.project": project, "motion.render": cancel}):
        try:
            ev.render_episode(job, ep, "lantern", wavs, images, {}, said.append, lambda: True)
            assert False, "not cancelled"
        except pipeline.Cancelled:
            pass
    assert len(calls) == 1 and sorted(p.name for p in job.iterdir()) == ["episode.json", "lines"]

    # the motion graphics work: the page of Ep. 3 of 8 over the plain picture
    pages = []

    def render(folder, out, fps=30, cancelled=None, timeout=None):
        pages.append(((folder / "index.html").read_text(encoding="utf-8"), fps, timeout))
        out.write_bytes(b"video")
    with stubbed(**{"pipeline.run_cmd": plain, "series.season_of": lambda j: (folder, SEASON),
                    "motion.ready": lambda: True, "motion.project": project, "motion.render": render}):
        assert ev.render_episode(job, ep, "lantern", wavs, images, {}, said.append, None) == job / "video.mp4"
    (html, fps, timeout), = pages  # HyperFrames draws ~6x real time: an episode gets far past the Shorts' 15 min
    assert timeout == max(motion.TIMEOUT, ev.SLOWEST * ev.timings(wavs, ep)[-1][1])
    assert fps == 24 and 'aria-label="SURVIVE THE MOTHMAN · EP. 3 · DAY 9"' in html and "Next: Ep. 4" in html
    assert sorted(p.name for p in job.iterdir()) == ["episode.json", "lines", "video.mp4"]

    # HyperFrames fails: ffmpeg burns 1920x1080 subtitles into the plain picture instead
    (job / "video.mp4").unlink()
    burned = []

    def run_cmd(args, cancelled=None, **kw):
        if args[0] != "ffmpeg":
            return plain(args, cancelled, **kw)
        burned.append((args, (kw["cwd"] / args[args.index("-vf") + 1].split("=", 1)[1]).read_text(encoding="utf-8")))
        (kw["cwd"] / args[-1]).write_bytes(b"burned")
        return subprocess.CompletedProcess(args, 0, "", "")

    def fail(folder, out, fps=30, cancelled=None, timeout=None):
        raise RuntimeError("HyperFrames failed: no Chrome")
    said.clear()
    with stubbed(**{"pipeline.run_cmd": run_cmd, "series.season_of": lambda j: (folder, SEASON),
                    "motion.ready": lambda: True, "motion.project": project, "motion.render": fail}):
        assert ev.render_episode(job, ep, "lantern", wavs, images, {}, said.append, None) == job / "video.mp4"
    assert (job / "video.mp4").read_bytes() == b"burned"
    assert any("Motion graphics failed" in s and "no Chrome" in s for s in said), said
    (args, ass), = burned
    assert args[args.index("-i") + 1] == "plain.mp4" and "-c:a" in args
    assert "PlayResX: 1920" in ass and "PlayResY: 1080" in ass, ass[:300]
    assert "SOMETHING IS SCRATCHING" in ass and "SUBSCRIBE" in ass  # Lantern's subtitles, in capitals
    assert sorted(p.name for p in job.iterdir()) == ["episode.json", "lines", "video.mp4"]
    skit_ep = {**ep, "lines": [{**ln, "who": "Jake", "say": "mia did this."} for ln in ep["lines"]]}
    jake = "%02X%02X%02X" % tuple(round(c * 255) for c in CAST["Jake"][0].color[::-1])  # ASS colours are BGR
    assert f"\\c&H{jake}&}}Mia did this." in ev.subtitles_ass(skit_ep, times, wavs, False, CAST)
    shutil.rmtree(job.parent.parent, ignore_errors=True)


def test_season_images_cached():
    folder = Path(tempfile.mkdtemp()) / "survive-the-mothman"
    series.save(folder, SEASON)
    drawn, looks, answer = [], [], ['{"wrong": []}']

    def draw(prompt, ref, size=None):
        drawn.append((prompt, size))
        return png_bytes()

    def gemini(prompt, json_mode=False, images=()):
        looks.append((prompt, images))
        if isinstance(answer[0], Exception):
            raise answer[0]
        return answer[0]
    ep1 = {"locations": {"TNT area": "abandoned concrete bunkers in a misty field, the creature was first seen here"},
           "props": {"the Mothman": "a winged shape perched on a bridge rail",
                     "muddy footprint": "a muddy boot print on a porch step"}}
    ep2 = {"locations": {"TNT area": "abandoned concrete bunkers in a misty field, the creature was first seen here",
                         "Silver Bridge": "a steel bridge over a dark river"}, "props": {}}
    with stubbed(**{"pipeline.draw": draw, "pipeline.gemini": gemini}):
        bg1, props1 = ev.season_images(folder, ep1)
        bg2, props2 = ev.season_images(folder, ep2)  # shares the TNT area: drawn once for the season
        assert bg2 == {"TNT area": folder / "backgrounds" / "tnt-area.png",
                       "Silver Bridge": folder / "backgrounds" / "silver-bridge.png"} and bg1["TNT area"].exists()
        assert props1 == {"the Mothman": folder / "props" / "the-mothman.png",
                          "muddy footprint": folder / "props" / "muddy-footprint.png"} and props2 == {}
        assert len(drawn) == 4 and [len(i) for _, i in looks] == [3, 1], (drawn, looks)  # one look per call
        assert sum("concrete bunkers" in p for p, _ in drawn) == 1
        assert all(size == pipeline.WIDE and "16:9" in p and "vertical" not in p for p, size in drawn), drawn
        by = {name: p for p, _ in drawn for name in ("bunkers", "winged", "boot print", "steel bridge") if name in p}
        # Lantern's places are outdoors, never a room; an insert is the same for both channels
        assert by["bunkers"].startswith(ev.PLACE_STYLE) and by["boot print"].startswith(ev.PROP_STYLE)
        assert not re.search(r"room|wall", by["bunkers"], re.I) and not re.search(r"room|wall", ev.PLACE_STYLE)
        assert SEASON["creature"] in by["winged"]  # the creature's insert (its full name) carries its one description
        assert SEASON["creature"] not in by["boot print"]
        assert SEASON["creature"] not in by["bunkers"]  # a background never draws it, even where it says "creature"
        assert all(i[:2] == b"\xff\xd8" for _, images in looks for i in images)  # JPEGs to look at
        look = looks[0][0]  # the pictures in drawing order: backgrounds, then inserts
        assert '1. a background, an empty place: "abandoned concrete bunkers' in look and '\n2. "a winged' in look
        assert "a person or a" in look and "photo-like human face" in look and "text" in look and '"wrong"' in look
        # no picture shows a person or a face: the cast are stickmen drawn over them, only the creature has a head
        assert "no people and no faces" in ev.PLACE_STYLE and "no people and no faces" in ev.STYLE
        assert "no people, no human faces" in ev.PROP_STYLE and "no faces" not in sv.PROP_STYLE  # Shorts' unchanged

        drawn.clear(), looks.clear()
        answer[0] = '{"wrong": [2, 9, "1"]}'  # the photo of a man: redrawn once, never looked at again
        ev.season_images(folder, {"locations": {"Cabin": "a log cabin porch at night"},
                                  "props": {"photo": "a framed photo of the landlord", "mug": "a coffee mug"}})
        assert [p.rsplit(" ", 2)[-2:] for p, _ in drawn] == [["at", "night"], ["the", "landlord"], ["coffee", "mug"],
                                                             ["the", "landlord"]] and len(looks) == 1

        drawn.clear(), looks.clear()
        answer[0] = pipeline.QuotaError("Gemini free-tier quota hit")  # the one look fails: all kept as drawn
        bg, _ = ev.season_images(folder, {"locations": {"Road": "an empty gravel road", "Farm": "a red barn"},
                                          "props": {}})
        assert len(drawn) == 2 and len(looks) == 1 and bg["Road"].exists() and bg["Farm"].exists()
        looks.clear()
        ev.season_images(folder, {"locations": {"Road": "an empty gravel road"}, "props": {}})
        assert looks == []  # nothing new: no look

    # Cloudflare's safety filter flags a picture: a new seed, then a gentler prompt, as the Shorts' scenes do
    flags = [2]

    def flagged(prompt, ref, size=None):
        drawn.append((prompt, size))
        if flags[0]:
            flags[0] -= 1
            raise pipeline.Flagged('Cloudflare HTTP 400: {"code":3030}')
        return png_bytes()
    drawn.clear()
    with stubbed(**{"pipeline.draw": flagged, "pipeline.gemini": gemini}):
        _, props = ev.season_images(folder, {"locations": {}, "props": {"frame": "an empty frame on a shelf"}})
        assert props["frame"].exists() and len(drawn) == 3 and drawn[0][0] == drawn[1][0]
        assert drawn[2][0] == drawn[0][0] + pipeline.GENTLER
        flags[0] = 3  # flagged every time: the job stops, saying which picture
        try:
            ev.season_images(folder, {"locations": {}, "props": {"sign": "a hand-painted sign"}})
            assert False, "flagged 3 times"
        except RuntimeError as e:
            assert "sign" in str(e) and "safety filter" in str(e), e
        assert not (folder / "props" / "sign.png").exists()

        drawn.clear()
        answer[0] = '{"wrong": []}'
        bray = {**SEASON, "title": "Survive the Beast of Bray Road", "source": "Beast of Bray Road",
                "creature": "a hairy wolf-like creature that walks on two legs"}
        series.save(folder.parent / "bray", bray)
        ev.season_images(folder.parent / "bray", {
            "locations": {"Bray Road": "a dark two-lane country road between cornfields"},
            "props": {"road sign": "a bent sign on Bray Road", "the beast": "the Beast of Bray Road in the corn",
                      "tracks": "big tracks of the creature in the mud"}})
        by = {name: p for p, _ in drawn for name in ("cornfields", "bent sign", "in the corn", "tracks") if name in p}
        # "Bray Road" is a place, in a background or an insert
        assert bray["creature"] not in by["cornfields"] and bray["creature"] not in by["bent sign"]
        assert bray["creature"] in by["in the corn"] and bray["creature"] in by["tracks"]

        drawn.clear()
        series.save(folder.parent / "war", {**SEASON, "title": "Prank War: The Thermostat", "creature": "",
                                            "source": ""})
        ev.season_images(folder.parent / "war", {"locations": {"kitchen": "a small kitchen"}, "props": {}})
        (kitchen, _), = drawn
        assert kitchen.startswith(ev.STYLE) and "room" in kitchen and "walls" in kitchen  # Roommate Wars: rooms
    shutil.rmtree(folder.parent, ignore_errors=True)


def test_thumbnail_size():
    job, folder, ep, wavs = episode_job()
    images = {"TNT area": folder / "bunkers.png"}
    images["TNT area"].write_bytes(png_bytes((1344, 768)))
    texts, orig = [], ev._text

    def spy(ctx, text, *args, **kw):
        texts.append(text)
        return orig(ctx, text, *args, **kw)
    ev._text = spy
    try:
        with stubbed():
            out = ev.episode_thumbnail(job, ep, SEASON, 3, images)
            size = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0",
                                   str(out)], capture_output=True, text=True, check=True).stdout.strip()
            assert out == job / "thumbnail.jpg" and size == "1280,720", size
            assert "DAY 9" in texts and "RED EYES" in " ".join(texts), texts  # Lantern: the episode's first day
            assert not (job / "thumbnail.png").exists()
            texts.clear()
            (job / "channel.txt").write_text("skits", encoding="utf-8")
            skit_ep = {**ep, "lines": [{**ln, "who": "Jake", "narrated": False} for ln in ep["lines"]]}
            ev.episode_thumbnail(job, skit_ep, {**SEASON, "hero": ["Jake"]}, 3, {})  # no picture: the backdrop
            assert "EP. 3" in texts and "RED EYES" in " ".join(texts), texts  # Roommate Wars: the episode number
    finally:
        ev._text = orig
    shutil.rmtree(job.parent.parent, ignore_errors=True)


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
