"""Job orchestration for the dashboard: runs a story from topic to finished video, a clip job to its clips.

No UI code. Errors and quota hits are written to jobs/<job>/note.txt for the dashboard to show.
"""
import ctypes
import json
import os
import re
import shutil
import threading
import time
import traceback
from datetime import date, datetime
from pathlib import Path

import analytics
import channels
import clips
import pipeline as p
from pipeline import gen_images

# Which job status each dashboard action is valid in; anything else is stale or a double submit.
ALLOWED: dict[str, set[str]] = {
    "approve_script": {"drafted"}, "save_script": {"drafted"},
    "regen": {"script_ok", "rendered"}, "approve_images": {"script_ok"},
    "rerender": {"rendered"}, "revise_script": {"rendered"}, "save_post": {"rendered"}, "thumbnail": {"rendered", "done"},
    "restyle": {"rendered"}, "youtube": {"rendered"}, "describe": {"rendered"},
    "rework": {"rendered"}, "rework_skit": {"rendered"},
    "drop": {"clips_ready"}, "repick": {"clips_ready"},
    "posted": {"rendered", "clips_ready"},
    "reject": {"drafted", "script_ok", "images_ok", "rendered", "clipping", "clips_ready"},
    "delete": {"done", "rejected"},
}

TOPICS: Path = p.ROOT / "topics.txt"
NICHE: Path = p.ROOT / "niche.txt"  # the channel's niche, set on the dashboard; missing = p.DEFAULT_NICHE
BUSY: set[str] = set()  # jobs with a step running; guarded by _lock
CANCEL: set[str] = set()  # busy jobs whose step should stop at its next safe point; guarded by _lock
_lock = threading.Lock()
_drawing = threading.Lock()  # one job draws its images at a time: it then renders on the CPU while the next draws
_waiting: dict[str, tuple] = {}  # jobs waiting to draw: name -> (viral score, -arrival); guarded by _lock
NOTE_LIMIT = 1500
SCHEDULER_INTERVAL = 30  # seconds between scheduler checks
STALE = "rerender"  # marker file: an image or the music changed after the video was made
REMADE = ("scenes.json", "scenes", "narration.wav", "narration.tmp.wav", "words.json", "clips", "video.mp4", "caption.txt",
          "comment.txt", "motion", STALE, "episode_script.json", "plain.json")
CANCELLED_NOTE = "Cancelled. Press Retry to pick up where it stopped, or Reject."
SUGGESTING = threading.Event()  # set while Gemini suggests topics; one request at a time
SUGGEST_ERROR: list[str] = []  # the last suggestion failure, until the home page shows it
FINDING: list[str] = []  # the theme Find best is searching, while it runs
FIND_ERROR: list[str] = []  # the last Find best failure, until the home page shows it
SEASON_WORK: dict[str, str] = {}  # channel key -> the season Gemini is writing ("" while it thinks of ideas); _lock
SEASON_ERROR: dict[str, str] = {}  # channel key -> the last New season failure, until the Series panel shows it


def allowed(action: str, status: str) -> bool:
    return status in ALLOWED.get(action, set())


def _claim(job: Path) -> bool:
    with _lock:
        if job.name in BUSY:
            return False
        BUSY.add(job.name)
        return True


def _release(job: Path) -> None:
    with _lock:
        BUSY.discard(job.name)
        CANCEL.discard(job.name)  # a late Cancel must not stop the next run


def is_busy(job: Path) -> bool:
    with _lock:
        return job.name in BUSY


def cancel(job: Path) -> bool:
    """Ask the running step to stop; False if nothing is running."""
    with _lock:
        if job.name in BUSY:
            CANCEL.add(job.name)
        return job.name in CANCEL


def cancelled(job: Path) -> bool:
    with _lock:
        return job.name in CANCEL


def _check(job: Path) -> None:
    if cancelled(job):
        raise p.Cancelled("cancelled")


def note(job: Path, text: str) -> None:
    """Message for the job page; empty text clears it."""
    if text:
        (job / "note.txt").write_text(text[-NOTE_LIMIT:], encoding="utf-8")
    else:
        (job / "note.txt").unlink(missing_ok=True)


def read_note(job: Path) -> str:
    try:
        return (job / "note.txt").read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def log(job: Path, text: str) -> None:
    """One timestamped progress line for the dashboard."""
    with open(job / "log.txt", "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%H:%M:%S}  {text}\n")


def read_log(job: Path, lines: int = 15) -> list[str]:
    try:
        return (job / "log.txt").read_text(encoding="utf-8").splitlines()[-lines:]
    except OSError:
        return []


def _save_scenes(job: Path, data: dict) -> None:
    (job / "scenes.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def _wait_to_draw(job: Path, say) -> None:
    """Take the drawing turn (the caller releases _drawing): the waiting job with the highest viral score goes first,
    ties to whoever came first, so the best topics finish first. Cancel works while waiting."""
    with _lock:
        _waiting[job.name] = (p.viral(job) or 0, -time.monotonic())
    try:
        if _drawing.locked():
            say("Waiting for another video's images to finish…")
        while True:
            with _lock:  # turn check and grab in one step: a blocked acquire would beat a better job arriving later
                if max(_waiting, key=_waiting.get) == job.name and _drawing.acquire(blocking=False):
                    return
            time.sleep(0.5)
            _check(job)
    finally:
        with _lock:
            _waiting.pop(job.name, None)


def _promote(job: Path, old: str, new: str) -> bool:
    """Move the job from old to new; False if it left old meanwhile, e.g. a Reject, which must win."""
    if p.get_status(job) != old:
        return False
    p.set_status(job, new)
    return True


def _pick_format() -> str:
    """A new script's format, by the channel's views (analytics.pick_format). Pending are this PC's jobs not yet
    posted, which on GitHub includes the weekly batch's earlier jobs this run, so its 7 don't all try one format.
    Analytics never stops a script: any failure is "facts"."""
    try:
        pending = [p.job_format(j) for j in jobs()
                   if (j / "format.txt").exists() and p.get_status(j) not in ("done", "rejected")]
        return analytics.pick_format(analytics.videos(), pending=pending)
    except Exception:
        return "facts"


def advance(job: Path) -> None:
    """Run steps until the job is finished or needs a human; script and images approve themselves.
    Blocks; use start() from request handlers."""
    if not _claim(job):
        return

    def say(text: str) -> None:  # every progress line is also a Cancel point; finished work is kept
        _check(job)
        log(job, text)

    try:
        note(job, "")
        if (job / "episode.json").exists():  # a long-form episode, on either channel
            return _advance_episode(job, say)
        if (job / "from_episode.json").exists():  # a Short cut from an episode (episode_shorts.py): the season's cast
            import series
            return _advance_skit(job, say, series.cast(channels.job_channel(job).key))
        if channels.job_channel(job).kind == "skit":  # Roommate Wars: its own steps, no story-format pick
            return _advance_skit(job, say)
        while True:
            action = p.next_action(job)
            if action == "await_script":
                if not (job / "script.txt").exists():
                    say("Writing script with Gemini…")
                    if not (job / "format.txt").exists():
                        (job / "format.txt").write_text(_pick_format(), encoding="utf-8")
                    topic = (job / "topic.txt").read_text(encoding="utf-8")
                    if not (job / "source.txt").exists():  # the story's article, kept for the scenes and description
                        (job / "source.txt").write_text(p.source_text(topic), encoding="utf-8")  # empty: none found
                    source = (job / "source.txt").read_text(encoding="utf-8")
                    script = p.write_script(topic, p.job_format(job), source=source)
                    (job / "script.txt").write_text(script, encoding="utf-8")
                log(job, "Script ready")
                if not _promote(job, "drafted", "script_ok"):
                    return
            elif action == "make_scenes":
                say("Splitting the script into scenes with Gemini…")
                _save_scenes(job, p.split_scenes((job / "script.txt").read_text(encoding="utf-8"), p.job_source(job),
                                                 p.searched_phrases(p.story_name(job))))
                start(_narrate_early, job)  # TTS (~45 s CPU) runs while the images generate
                say(f"{len(p._scenes(job)['scenes'])} scenes ready")
            elif action == "make_images":
                _wait_to_draw(job, say)
                try:
                    say({"pc": "Drawing scene images on this PC (about 90 s each)…", "cloud": "Generating scene images "
                         "with Cloudflare…", "both": "Drawing scene images on this PC and Cloudflare together…"}.get(p.image_mode(), "Drawing scene images (this PC while you're here, else "
                                                 "Cloudflare)…"))
                    gen_images(job / "scenes.json", on_image=lambda done, total, n: say(f"Image {done}/{total} done"))
                    try:  # a free second look: images that miss their words are redrawn once; it never stops a video
                        say("Checking that each image shows its words (Gemini)…")
                        fixes = p.check_images(job)
                        if p.image_mode() == "cloud" and (kept := sorted(set(fixes) - {1})):
                            log(job, f"Cloudflare only: scenes {str(kept)[1:-1]} kept as drawn (~60 free images a day)")
                            fixes = {1: fixes[1]} if 1 in fixes else {}  # the opening frame matters most
                        if fixes:
                            data = p._scenes(job)
                            for n, prompt in fixes.items():
                                s = data["scenes"][n - 1]  # the fix describes the creature itself when it is in it
                                s["image_prompt"], s["shows_creature"] = prompt, "creature" in prompt.lower()
                            _save_scenes(job, data)
                            say(f"Redrawing scene{'s' if len(fixes) > 1 else ''} "
                                f"{', '.join(map(str, sorted(fixes)))} to match their words…")
                            gen_images(job / "scenes.json", only=set(fixes),
                                       on_image=lambda done, total, n: say(f"Redrawn {done}/{total}"))
                    except p.Cancelled:
                        raise
                    except Exception as e:
                        log(job, f"Image check skipped: {e}")
                finally:
                    _drawing.release()
            elif action == "await_images":
                log(job, "Images ready")
                if not _promote(job, "script_ok", "images_ok"):
                    return
            elif action == "render":
                p.render(job, on_step=say, cancelled=lambda: cancelled(job))
                if not _promote(job, "images_ok", "rendered"):  # rejected while rendering
                    return
                try:  # every finished video gets a thumbnail; one that fails never undoes the video
                    p.make_thumbnail(job)
                except Exception as e:
                    log(job, f"Thumbnail failed: {e}. Make one on the video page.")
                _phone_copy(job)
                log(job, "Video ready")
            elif action == "transcribe":
                say("Transcribing with Whisper (CPU); long videos take a while…")
                clips.transcribe(job, on_step=say, cancelled=lambda: cancelled(job))
            elif action == "pick_moments":
                say("Picking the best moments with Gemini…")
                say(f"{len(clips.pick_moments(job))} moments picked")
            elif action == "cut_clips":
                clips.cut_clips(job, on_step=say, cancelled=lambda: cancelled(job))
                if not _promote(job, "clipping", "clips_ready"):  # rejected while cutting
                    return
                _phone_copy(job)
                log(job, "Clips ready: watch them and post")
            else:
                return
    except p.Cancelled:
        log(job, "Cancelled")
        if unfinished(job):  # not when it was rejected or finished; the note keeps resume_all off it
            note(job, CANCELLED_NOTE)
    except p.QuotaError as e:
        note(job, f"{e}. Retrying on the next daily run.")
        log(job, f"Stopped: {e}")
    except Exception as e:  # status is unchanged, so a retry resumes from the failed step
        note(job, f"Failed: {e}")
        log(job, f"Failed: {e}")
    finally:
        _release(job)


def _skit_cast() -> dict:
    import skit
    return skit.load_cast(channels.get("skits").folder / "cast.json")


def _voice_lines(job: Path, data: dict, cast: dict) -> list[Path]:
    """One wav per line in job/lines, NN.wav; lines voiced before (a retry) are kept. lines/engine.txt names every
    voices engine that voiced any, for the post's voice credit (pipeline.voice_credits). Chatterbox nearly fills the
    4 GB graphics card, so it holds the card's lock, which every local image takes (Lantern's Redo image too), and
    lets go of the card before releasing it."""
    import voices
    (job / "lines").mkdir(exist_ok=True)
    wavs = [job / "lines" / f"{n:02d}.wav" for n in range(1, len(data["lines"]) + 1)]
    if all(w.exists() for w in wavs):
        return wavs
    with p._gpu_lock:
        used = job / "lines" / "engine.txt"
        names = set(used.read_text(encoding="utf-8").split()) if used.exists() else set()
        now = {voices.engine(cast[ln["who"]][1]).name for ln, out in zip(data["lines"], wavs) if not out.exists()}
        used.write_text(" ".join(sorted(names | now)), encoding="utf-8")
        try:
            for ln, out in zip(data["lines"], wavs):
                if not out.exists():
                    _check(job)
                    voices.speak(ln["say"], cast[ln["who"]][1], ln["face"], out, tone=ln.get("tone", "normal"))
        finally:
            voices.release()
    return wavs


def _voiced(job: Path, data: dict, cast: dict, say) -> list[Path]:
    """The voices for the render; a line lost since they were made is voiced on the card again."""
    if not all((job / "lines" / f"{n:02d}.wav").exists() for n in range(1, len(data["lines"]) + 1)):
        _on_card(job, say, lambda: _voice_lines(job, data, cast))
    return _voice_lines(job, data, cast)


def _advance_skit(job: Path, say, cast: dict | None = None) -> None:
    """A Roommate Wars skit (skit.py, skit_video.py): Gemini writes it; in one turn on the graphics card the
    backgrounds are drawn, then the voices made; then the Short and its thumbnail. Each step's work is kept, so a
    retry resumes where it stopped. cast: who plays it, Roommate Wars' cast.json when None. A Short cut from an episode
    (episode_shorts.py) comes in at script_ok with its skit.json, voices and pictures already there."""
    import skit
    import skit_video
    cast = cast or _skit_cast()
    if p.get_status(job) == "drafted":
        if not (job / "skit.json").exists():
            say("Writing the skit with Gemini…")
            niche = " ".join(_lines(niche_path("skits"))) or skit.DEFAULT_NICHE
            data = skit.write_skit((job / "topic.txt").read_text(encoding="utf-8"), cast, niche)
            (job / "skit.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        log(job, "Skit ready")
        if not _promote(job, "drafted", "script_ok"):
            return
    data = skit.load(job)
    if p.get_status(job) == "script_ok":
        _on_card(job, say, lambda: (say("Drawing the backgrounds…"), skit_video.backgrounds(job, data),
                                    skit_video.props(job, data)),
                 lambda: (say("Making the voices…"), _voice_lines(job, data, cast)))
        log(job, "Backgrounds and voices ready")
        if not _promote(job, "script_ok", "images_ok"):
            return
    if p.get_status(job) == "images_ok":
        wavs = _voiced(job, data, cast, say)
        skit_video.render_skit(job, data, cast, wavs, say, cancelled=lambda: cancelled(job))
        if not _promote(job, "images_ok", "rendered"):  # rejected while rendering
            return
        try:  # a thumbnail that fails never undoes the video
            skit_video.skit_thumbnail(job, data, cast)
        except Exception as e:
            log(job, f"Thumbnail failed: {e}")
        p.caption(job)
        _phone_copy(job)
        log(job, "Video ready")


UNCHECKED = {  # episode.episode_checks' facts messages with no verdict, and the note each stops an episode with
    "Facts: couldn't be checked": "Facts couldn't be checked (Gemini busy); press Retry later",
    "Facts: the season's article (source.txt) is missing": "Facts can't be checked: the season's article is missing "
                                                           "({article}). Put it back, then press Retry"}


def _advance_episode(job: Path, say) -> None:
    """A long-form episode (episode.py, episode_video.py) of the season its episode.json names: Gemini writes it into
    episode_script.json, and failing checks get one rework ("reworked" in the script), the version passing more
    checks kept; in one turn on the graphics card the season's pictures are drawn, then the voices made; then the
    16:9 video and its thumbnail, the episode in the season's story so far, and its Shorts. Facts with no verdict stop
    it before the rework and the pictures: it is never made with unchecked facts, and its rework fixes the facts' too.
    Each step's work is kept, so a retry resumes where it stopped."""
    import episode
    import episode_video
    import series
    folder, _ = series.season_of(job)
    season, n = episode.load_season(folder), json.loads((job / "episode.json").read_text(encoding="utf-8"))["n"]
    ch, script = channels.job_channel(job), job / episode.SCRIPT
    cast = series.cast(ch.key)

    def unchecked(failed: list[str]) -> str:  # the note for facts with no verdict; "" when they had one
        return next((why.format(article=folder / "source.txt") for msg in failed
                     for start, why in UNCHECKED.items() if msg.startswith(start)), "")

    def save(ep: dict) -> None:
        script.write_text(json.dumps(ep, ensure_ascii=False, indent=1), encoding="utf-8")
    if p.get_status(job) == "drafted":
        if script.exists():  # a retry: checked again, as the facts may not have been
            ep = json.loads(script.read_text(encoding="utf-8"))
        else:
            say("Writing the episode with Gemini…")
            ep = episode.write_episode(season, n, cast, ch.kind)
            save(ep)  # kept, should the rework fail
        failed, facts = _checked(ep, season, n)
        if failed and not unchecked(failed) and not ep.get("reworked"):  # one rework, sent only checked failures
            say(f"Reworking the episode with Gemini: {' | '.join(failed)}")
            redo = episode.rework_episode(ep, season, n, cast, ch.kind, failed)
            again, redo_facts = _checked(redo, season, n)
            if len(again) < len(failed):
                ep, failed, facts = redo, again, redo_facts
            ep = {**ep, "reworked": True}
            save(ep)
        _save_facts(job, facts)  # the kept version's, for its page
        if why := unchecked(failed):
            note(job, why)  # stays drafted: resume_all and Retry check it again
            return log(job, f"Stopped: {why}")
        log(job, "Episode script ready" + (f", still failing: {' | '.join(failed)}" if failed else ""))
        if not _promote(job, "drafted", "script_ok"):
            return
    ep = json.loads(script.read_text(encoding="utf-8"))
    data = episode.as_skit(ep)
    if p.get_status(job) == "script_ok":
        _on_card(job, say, lambda: (say("Drawing the season's pictures…"), episode_video.season_images(folder, ep)),
                 lambda: (say("Making the voices…"), _voice_lines(job, data, cast)))
        log(job, "Pictures and voices ready")
        if not _promote(job, "script_ok", "images_ok"):
            return
    if p.get_status(job) == "images_ok":
        wavs = _voiced(job, data, cast, say)
        images, props = episode_video.season_images(folder, ep)  # drawn before: found in the season's folder
        episode_video.render_episode(job, ep, ch.key, wavs, images, props, say, lambda: cancelled(job))
        try:  # a thumbnail that fails never undoes the video
            episode_video.episode_thumbnail(job, ep, season, n, images)
        except Exception as e:
            log(job, f"Thumbnail failed: {e}")
        if not _promote(job, "images_ok", "rendered"):  # rejected while rendering
            return
        log(job, "Video ready")
    if p.get_status(job) == "rendered" and unrecorded(job):  # its place in the story so far, as its script now is
        series.record(folder, n, job, ep["day_range"], ep["summary"], ep["locations"])
        if p.get_status(job) == "rejected":  # rejected as it was recorded: out of the story again (web.act), no Shorts
            return series.unrecord(folder, job)
        log(job, f"Ep. {n} added to the season's story so far")
    if p.get_status(job) == "rendered":  # its Shorts (episode_shorts.py); on Retry, the ones still missing
        import episode_shorts
        if episode_shorts.missing(job):
            try:  # a failure never undoes the episode: it stays stalled, so Retry makes the rest
                episode_shorts.make_shorts(job)
            except Exception as e:
                log(job, f"Shorts not all made: {e}. Press Retry to make the rest.")
        _phone_copy(job)


def unrecorded(job: Path) -> bool:
    """A rendered episode whose season's story so far doesn't hold it as its script now stands: not there (its record
    failed after the render), or there with another summary or day range (Fix all remade it). advance records it
    again, its places with it. False when its season or script can't be read."""
    import episode
    import series
    try:
        _, season = series.season_of(job)
        ep = json.loads((job / episode.SCRIPT).read_text(encoding="utf-8"))
        entry = next((e for e in season["episodes"] if e["job"] == job.name), None)
        return entry is None or (entry["summary"], entry["day_range"]) != (ep["summary"], ep["day_range"])
    except (OSError, ValueError, KeyError, TypeError):
        return False


def reject_shorts(job: Path) -> None:
    """Rejects the Shorts cut from the episode job that aren't posted or rejected yet, stopping any being made: Fix all
    does before its remake cuts new ones, and Reject with the episode."""
    for short in jobs():
        try:
            mine = json.loads((short / "from_episode.json").read_text(encoding="utf-8"))["episode_job"] == job.name
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if mine and p.get_status(short) not in ("done", "rejected"):
            p.set_status(short, "rejected")
            cancel(short)


FACTS = "facts.json"  # an episode's facts verdict, [passed, message], as advance or Fix all got it: its page shows it
# and never asks Gemini itself


def _checked(ep: dict, season: dict, n: int, seconds: list[float] | None = None) -> tuple[list[str], list | None]:
    """episode.episode_checks' failing messages for ep, and its facts verdict ([passed, message]; None for a season
    with no article, Roommate Wars')."""
    import episode
    results = episode.episode_checks(ep, season, n, seconds)
    return [msg for ok, msg in results if not ok], (list(results[-1]) if season.get("source") else None)


def _save_facts(job: Path, facts: list | None) -> None:
    if facts:
        (job / FACTS).write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")


def new_episode(key: str) -> Path:
    """The channel's season's next episode as a new drafted job, its episode.json naming the season and n, for
    advance to make: the lowest number neither recorded nor held by one of its jobs not rejected, so a rejected
    earlier episode is made again, never a second copy of a later one. A ValueError when there is no season being
    made (every season is finished), one of its episodes is still being made (each is written from the ones before
    it), or every number is made or waiting to be posted."""
    import series
    with _lock:  # two quick presses make one job
        folder = series.current(key)
        if folder is None:
            raise ValueError("no season to continue: start a new one")
        season = series.load(folder)
        taken = {e["n"] for e in season["episodes"]}
        for j in jobs():
            mark = json.loads((j / "episode.json").read_text(encoding="utf-8")) if (j / "episode.json").exists() else {}
            if mark.get("season") != folder.name or channels.job_channel(j).key != key:
                continue
            status = p.get_status(j)
            if status not in ("rendered", "done", "rejected"):
                raise ValueError(f"{(j / 'topic.txt').read_text(encoding='utf-8')} is still being made")
            if status != "rejected":
                taken.add(mark["n"])
        n = next((k for k in range(1, season["episodes_planned"] + 1) if k not in taken), None)
        if n is None:
            raise ValueError(f"every episode of {season['title']} is made: post the ones waiting")
        job = p.new_job(f"{season['title']} Ep. {n}", channel=key, status=None)  # unseen by jobs() till it's marked
        (job / "episode.json").write_text(json.dumps({"season": folder.name, "n": n}), encoding="utf-8")
        p.set_status(job, "drafted")
    return job


def premises_path(key: str) -> Path:
    return p.JOBS / f".premises-{key}.json"


def premises(key: str) -> list[dict]:
    """The season ideas New season got from Gemini (series.propose's), kept until one is made; [] for none."""
    try:
        return json.loads(premises_path(key).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def season_work(key: str, fn, *args, title: str = "") -> bool:
    """fn(key, *args) in the background: one piece of season work a channel at a time (title: the season it writes,
    "" while it thinks of ideas). False when one is already running, e.g. after a double press."""
    with _lock:
        if key in SEASON_WORK:
            return False
        SEASON_WORK[key] = title
    SEASON_ERROR.pop(key, None)
    start(fn, key, *args)
    return True


def _line(text: str, most: int = 160) -> str:
    """text on one short line for the Series panel: a Gemini error can carry 500 characters of its reply."""
    text = " ".join(text.split())
    return text if len(text) <= most else text[:most - 1].rstrip() + "…"


def propose_seasons(key: str) -> None:
    """New season, in the background: Gemini's 3 season ideas (series.propose), kept for the Series panel to pick."""
    import series
    try:
        picks = series.propose(key)
        if not picks:
            raise ValueError("none of Gemini's ideas could be used; try again")
        p.JOBS.mkdir(parents=True, exist_ok=True)
        premises_path(key).write_text(json.dumps(picks, ensure_ascii=False), encoding="utf-8")
    except Exception as e:  # quota, network or a broken reply: the panel says so and offers New season again
        SEASON_ERROR[key] = _line(f"Couldn't get season ideas: {e}")
    finally:
        with _lock:
            SEASON_WORK.pop(key, None)


def create_season(key: str, pick: dict) -> None:
    """A picked idea's season, in the background (series.create: its article, then Gemini's plan). The ideas go once
    it is made; a failure keeps them, to pick again."""
    import series
    try:
        series.create(key, pick)
        premises_path(key).unlink(missing_ok=True)
    except Exception as e:
        SEASON_ERROR[key] = _line(f"Couldn't write the season “{pick.get('title', '')}”: {e}")
    finally:
        with _lock:
            SEASON_WORK.pop(key, None)


def rework_episode(job: Path) -> None:
    """An episode's Fix all, in the background: Gemini rewrites it to pass its failing checks (never sent the facts
    that got no verdict), and a version passing more checks is made again from its script: its facts checked, then
    its voices, video, place in the story and Shorts; the Shorts cut from the old one and not yet posted are
    rejected. A rewrite that does no better leaves the finished episode as it was. Once voiced, the episode is judged
    on its voices' real lengths, as its page shows them, and the rewrite (not voiced yet) on its estimated lengths
    scaled as the old one's ran against its estimate. Its facts verdict is saved for the page (FACTS), so Fix all also
    checks facts the page shows as not checked. An episode already on YouTube is never made again."""
    import episode
    import episode_video
    import series
    import skit
    if not _claim(job):
        return
    remake = False
    try:
        note(job, "")
        if (job / "youtube.txt").exists():
            return note(job, "It's on YouTube already, so Fix all won't make it again: fix it in YouTube Studio.")
        log(job, "Fixing the episode's checks with Gemini…")
        folder, _ = series.season_of(job)
        season, n = episode.load_season(folder), json.loads((job / "episode.json").read_text(encoding="utf-8"))["n"]
        ch, script = channels.job_channel(job), job / episode.SCRIPT
        ep = json.loads(script.read_text(encoding="utf-8"))
        times = episode_video.voice_times(job, ep)
        real = [end - start for start, end in times] if times else None
        failed, facts = _checked(ep, season, n, real)
        _save_facts(job, facts)
        fixable = [msg for msg in failed if not msg.startswith(tuple(UNCHECKED))]
        if not fixable:
            return note(job, "Nothing for Gemini to fix" + ("; its facts couldn't be checked: press Fix all again "
                                                            "later" if failed else ""))
        redo = episode.rework_episode(ep, season, n, series.cast(ch.key), ch.kind, fixable)
        scale = sum(real) / sum(skit.estimate_seconds(ln["say"]) for ln in ep["lines"]) if real else 1
        again, _ = _checked(redo, season, n, [skit.estimate_seconds(ln["say"]) * scale for ln in redo["lines"]]
                            if real else None)  # no voices: estimated at its engine's rate, as the page does
        if len(again) >= len(failed):
            return note(job, "Fix all found no better version: the episode stays as it was.")
        script.write_text(json.dumps({**redo, "reworked": True}, ensure_ascii=False, indent=1), encoding="utf-8")
        for name in ("lines", "video.mp4", "thumbnail.jpg", "comment.txt", "shorts.json"):  # Shorts picked anew
            path = job / name
            shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)
        reject_shorts(job)  # cut from the old version: new ones are cut from this one
        p.set_status(job, "drafted")  # advance checks its facts first: never made with unchecked facts
        remake = True
        log(job, "Reworked the episode")
    except Exception as e:  # quota, network: everything stays as it was
        note(job, f"Couldn't fix the episode: {e}")
        log(job, f"Couldn't fix the episode: {e}")
    finally:
        _release(job)
    if remake:
        advance(job)


def _on_card(job: Path, say, *steps) -> None:
    """Runs the steps in this job's drawing turn, so no other job draws while this one's backgrounds and voices use
    the graphics card (each step also takes the card's own lock: local_image, _voice_lines)."""
    _wait_to_draw(job, say)
    try:
        for step in steps:
            step()
    finally:
        _drawing.release()


def _narrate_early(job: Path) -> None:
    """Background narration; the render waits for it, or narrates itself if this failed."""
    try:
        p.narrate(job)
    except Exception as e:
        try:
            log(job, f"Narration failed: {e}. The render will try again.")
        except OSError:  # the job folder was deleted meanwhile
            pass


def regen_scene(job: Path, n: int, prompt: str | None = None) -> None:
    """Redo scene n's image, first saving a new prompt if one is given."""
    if not _claim(job):
        return note(job, "Busy, try again in a moment.")
    try:
        note(job, "")
        if prompt and prompt.strip():
            data = p._scenes(job)
            s = data["scenes"][n - 1]  # the creature's description is added only while the prompt keeps the creature
            s["image_prompt"], s["shows_creature"] = prompt.strip(), "creature" in prompt.lower()
            _save_scenes(job, data)
        log(job, f"Regenerating scene {n}…")
        gen_images(job / "scenes.json", {n})
        log(job, f"Scene {n} done")
    except p.QuotaError as e:
        note(job, f"Scene {n}: {e}. Quota resets at 00:00 UTC.")
        log(job, f"Scene {n} stopped: {e}")
    except Exception as e:
        note(job, f"Scene {n} failed: {e}")
        log(job, f"Scene {n} failed: {e}")
    finally:
        _release(job)


def delete(job: Path) -> None:
    """Remove a posted or rejected job's folder. It is renamed first, so a file in use leaves the job whole."""
    if not allowed("delete", p.get_status(job)) or not _claim(job):
        return
    trash = job.with_name(f".deleted-{job.name}-{time.time_ns()}")
    try:
        job.rename(trash)
    except OSError as e:
        return note(job, f"Couldn't delete: {e}. Close the video if it is playing, then try again.")
    finally:
        _release(job)
    shutil.rmtree(trash, ignore_errors=True)


def start(fn, *args) -> None:
    threading.Thread(target=fn, args=args, daemon=True).start()


def topics_path(key: str = "lantern") -> Path:
    """The channel's Up next list; Lantern's is TOPICS, so tests can still point it elsewhere."""
    ch = channels.get(key)
    return TOPICS if ch.key == channels.DEFAULT else channels.topics_file(ch)


def niche_path(key: str = "lantern") -> Path:
    ch = channels.get(key)
    return NICHE if ch.key == channels.DEFAULT else channels.niche_file(ch)


def niche_updated() -> dict[str, str]:
    """Each channel's last weekly niche update, an ISO date, from JOBS/.last_niche."""
    try:
        return json.loads((p.JOBS / ".last_niche").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def niche_due(last: str, today: date) -> bool:
    """Due when the last update (an ISO date; "" for never) was in an earlier Monday-to-Sunday week: so Monday's
    daily run, or the first one that week the PC is on."""
    try:
        return date.fromisoformat(last).isocalendar()[:2] != today.isocalendar()[:2]
    except ValueError:
        return True


def update_niche(key: str, today: date | None = None) -> None:
    """Rewrite that channel's niche (analytics.new_niche). The line it replaces goes to JOBS/.niche_history.jsonl
    first, so nothing typed is lost. A Gemini error raises, leaving the niche as it was."""
    today, path = today or date.today(), niche_path(key)
    new = analytics.new_niche(key, " ".join(_lines(path)), today)
    old = " ".join(_lines(path))  # as it is now: the user may have saved an edit while Gemini worked
    p.JOBS.mkdir(parents=True, exist_ok=True)
    if new != old:
        with open(p.JOBS / ".niche_history.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"date": today.isoformat(), "channel": key, "old": old, "new": new}) + "\n")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(new, encoding="utf-8")
    (p.JOBS / ".last_niche").write_text(json.dumps({**niche_updated(), key: today.isoformat()}), encoding="utf-8")


def weekly_niches(today: date | None = None) -> None:
    """Each channel's niche, rewritten once a week from its numbers and the week's trends. One that fails (quota,
    network) is printed and tried again on the next daily run; the others go ahead."""
    today = today or date.today()
    for key in channels.CHANNELS:
        if niche_due(niche_updated().get(key, ""), today):
            try:
                update_niche(key, today)
            except Exception as e:
                print(f"{channels.get(key).name}'s weekly niche not updated, trying again tomorrow: {e}")


def pop_topic(path: Path | None = None, n: int = 0) -> str | None:
    """Takes topic n (0: the next one) out of the list; None when there is no such topic."""
    path = path or TOPICS
    lines = _lines(path)
    if not 0 <= n < len(lines):
        return None
    topic = lines.pop(n)
    path.write_text("".join(l + "\n" for l in lines), encoding="utf-8")
    return topic  # with its "[NN% viral]" score, if any: new_job keeps that aside


def _lines(path: Path) -> list[str]:
    return [l.strip() for l in path.read_text(encoding="utf-8").splitlines() if l.strip()] if path.exists() else []


def suggest(theme: str = "", channel: str = "lantern") -> bool:
    """Ask Gemini for fresh topics in the background, since it takes seconds; with a theme (Find best) the best
    one in it starts at once. False if a request is already running, e.g. after a double click."""
    with _lock:
        if SUGGESTING.is_set():
            return False
        SUGGESTING.set()
        FINDING[:] = [theme] if theme else []
    SUGGEST_ERROR.clear()
    FIND_ERROR.clear()
    start(_suggest, theme, *([] if channel == channels.DEFAULT else [channel]))  # Lantern's call as it always was
    return True


def _suggest(theme: str = "", channel: str = "lantern") -> None:
    errors = FIND_ERROR if theme else SUGGEST_ERROR
    ch, topics = channels.get(channel), topics_path(channel)
    try:
        avoid = _lines(topics) + [t for j in jobs() if channels.job_channel(j) == ch for t in _lines(j / "topic.txt")[:1]]
        niche = " ".join(_lines(niche_path(channel)))
        asked = analytics.rival_comments(channel)  # what viewers ask for on rival Shorts, from the cache
        if ch.kind == "skit":
            import skit
            new = skit.suggest_skit_topics(avoid, niche=niche, asked=asked, theme=theme)
        else:
            new = p.suggest_topics(avoid, theme=theme, niche=niche, asked=asked)
        # appended to the file as it is now: the daily run may have taken a topic while Gemini worked
        current = _lines(topics)
        have = {l.split(":", 1)[0].strip().casefold() for l in current}  # each line starts "Article title:"
        new = [l for l in new if l.split(":", 1)[0].strip().casefold() not in have]
        if theme:
            if not new:
                errors[:] = [f"No new prank for “{theme}”. Try other words, like a place or an everyday thing."
                             if ch.kind == "skit" else f"No story for “{theme}” had its own Wikipedia article. Try "
                             "other words, like a place, a person or a creature's name."]
                return
            start(advance, p.new_job(new.pop(0), channel=ch.key))  # the runners-up join Up next
        topics.parent.mkdir(parents=True, exist_ok=True)
        topics.write_text("".join(l + "\n" for l in current + new), encoding="utf-8")
    except Exception as e:  # quota, network or a bad reply
        what = "a prank" if ch.kind == "skit" else "a story"
        errors[:] = [f"Couldn't find {what} for “{theme}”: {e}" if theme else f"Couldn't get suggestions: {e}"]
    finally:
        FINDING.clear()
        SUGGESTING.clear()


def jobs() -> list[Path]:
    return sorted(j for j in p.JOBS.glob("*") if not j.name.startswith(".") and (j / "status").exists())


POST_TIPS = ("Before posting: YouTube: Altered content = Yes, Made for kids = No. Instagram/Facebook: AI info on. "
             "Best time: 7-9 PM New York time.\n")


def kit_dir() -> Path | None:
    """Where finished upload kits are copied for the phone: KIT_DIR, else "Shorts Studio" in OneDrive, which syncs
    it so the kit opens in the OneDrive app with this PC off. KIT_DIR=off turns it off."""
    custom = os.environ.get("KIT_DIR", "").strip()
    if custom:
        return None if custom.lower() == "off" else Path(custom)
    return Path(os.environ["OneDrive"]) / "Shorts Studio" if os.environ.get("OneDrive") else None


def kit(job: Path) -> tuple[list[Path], str]:
    """What posting a finished job takes: the video (or the kept clips), its thumbnail, and the text to paste."""
    if clips.is_clip(job):
        files, post = [], ""
        for n, c in enumerate(clips.moments(job) if (job / "moments.json").exists() else [], 1):
            path = clips.clip_path(job, c)
            if not c.get("dropped") and path.exists():
                files.append(path)
                post += f"Clip {n}: {c['hook']}\n\n{clips.caption(job, n)}\n\n"
        return files, post
    if not (job / "video.mp4").exists():
        return [], ""
    title = p.posted_title(job)
    comment =(job / "comment.txt").read_text(encoding="utf-8").strip() if (job / "comment.txt").exists() else ""
    return ([f for f in (job / "video.mp4", job / "thumbnail.jpg") if f.exists()],
            f"{title}\n\n{p.caption(job)}\n\n" + (f"Pinned comment: {comment}\n\n" if comment else ""))


COMMENT_PROMPT = """Write the first comment the channel itself posts and pins under this Short, to get viewers talking.
One line under 120 characters: a question or playful choice viewers want to answer, about this video. At most one
emoji; no hashtags, no links, no asking to like or subscribe, and not the description's own closing question.
Return only JSON shaped like: {{"comment": "..."}}

Post:
{post}"""


def pin_comment(job: Path) -> str:
    """The comment to pin under the post (comment.txt): Gemini writes it once from the post's title and description,
    so the comments open with a question. "" for clips, or before there is a video."""
    saved = job / "comment.txt"
    if saved.exists():
        return saved.read_text(encoding="utf-8").strip()
    post = "" if clips.is_clip(job) else kit(job)[1]
    if not post:
        return ""
    text = " ".join(str(json.loads(p.gemini(COMMENT_PROMPT.format(post=post), json_mode=True))["comment"]).split())
    saved.write_text(text[:150], encoding="utf-8")
    return text[:150]


def export_kit(job: Path) -> None:
    """Copies the job's kit to kit_dir()/<job>: a file only when this one is newer, post.txt every time."""
    home, (files, post) = kit_dir(), kit(job)
    if not home or not files:
        return
    folder = home / job.name
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.iterdir():  # e.g. a clip dropped since the last copy
        if old.name != "post.txt" and old.name not in {f.name for f in files}:
            old.unlink()
    for f in files:
        copy = folder / f.name
        if not copy.exists() or copy.stat().st_mtime < f.stat().st_mtime:
            shutil.copy2(f, copy)  # keeps the time, so an unchanged video is never copied again
    (folder / "post.txt").write_text(post + POST_TIPS, encoding="utf-8")


def restyle_images(job: Path) -> None:
    """Redo all images: every scene drawn again (in the story's palette), then the video rendered again, voice kept.
    Each image is replaced only as its new one arrives and the status stays "rendered" until all are in, so a quota
    hit or failure leaves a finished, postable video instead of a broken job."""
    if not _claim(job):
        return
    redrawn = False
    try:
        note(job, "")
        count = len(p._scenes(job)["scenes"])
        log(job, "Drawing every scene again…")
        gen_images(job / "scenes.json", only=set(range(1, count + 1)),
                   on_image=lambda done, total, n: (_check(job), log(job, f"Image {done}/{total} done")))
        redrawn = _promote(job, "rendered", "images_ok")
    except p.QuotaError as e:
        note(job, f"{e}: kept the video as it was. Press Redo all images again after 8 AM (00:00 UTC), "
                  "when the daily allowance resets.")
        log(job, f"Stopped: {e}")
    except Exception as e:  # Cancel, network, a blocked prompt: the video stays as it was
        note(job, f"Redo all images stopped ({e}); kept the video as it was.")
        log(job, f"Redo all images stopped: {e}")
    finally:
        _release(job)
    if redrawn:
        advance(job)  # renders with the new images, then remakes the thumbnail


def describe_post(job: Path) -> None:
    """The Rewrite description button, in the background: a fresh long description from Gemini."""
    if not _claim(job):
        return
    try:
        note(job, "")
        log(job, "Writing a longer description with Gemini…")
        p.write_description(job)
        log(job, "Description rewritten")
        _phone_copy(job)
    except Exception as e:  # quota, network: the old description stays
        note(job, f"Couldn't rewrite the description: {e}")
        log(job, f"Couldn't rewrite the description: {e}")
    finally:
        _release(job)


def unmake(job: Path) -> None:
    """Deletes everything made from the script (scenes, images, voice, video), so advance makes it all again."""
    for path in (job / name for name in REMADE):
        shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)


def rework(job: Path) -> None:
    """The viral check's Fix all button, in the background: one pass for every failing check. A failing script check
    rewrites the script and the video is made again from it, which writes a new title and description too; otherwise
    Gemini fixes the title and description in place. The finished video stays until Gemini has answered."""
    if not _claim(job):
        return
    remake = False
    try:
        note(job, "")
        log(job, "Fixing the viral checks with Gemini…")
        failing = {part for (ok, _), part in zip(p.viral_checks(job), p.CHECK_PARTS) if not ok}
        if "script" in failing:
            (job / "script.txt").write_text(p.rework_script(job), encoding="utf-8")
            unmake(job)
            p.set_status(job, "script_ok")
            remake = True
        else:
            if "title" in failing:
                p.rework_title(job)
            if "description" in failing:
                p.write_description(job)
            _phone_copy(job)
        log(job, "Fixed the viral checks")
    except Exception as e:  # quota, network: everything stays as it was
        note(job, f"Couldn't fix the viral checks: {e}")
        log(job, f"Couldn't fix the viral checks: {e}")
    finally:
        _release(job)
    if remake:
        advance(job)  # scenes, images, voice and video from the new script


def rework_skit(job: Path) -> None:
    """A skit's Rework script button, in the background: Gemini rewrites the skit to pass its failing checks, then the
    voices and the Short are made again (backgrounds of unchanged locations are kept). The old Short stays until
    Gemini has answered."""
    import skit
    if not _claim(job):
        return
    remake = False
    try:
        note(job, "")
        log(job, "Reworking the skit with Gemini…")
        niche = " ".join(_lines(niche_path("skits"))) or skit.DEFAULT_NICHE
        data = skit.rework_skit(skit.load(job), (job / "topic.txt").read_text(encoding="utf-8"), _skit_cast(), niche)
        (job / "skit.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        for name in ("lines", "video.mp4", "thumbnail.jpg", "caption.txt", "comment.txt"):
            path = job / name
            shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)
        p.set_status(job, "script_ok")
        remake = True
        log(job, "Reworked the skit")
    except Exception as e:  # quota, network: everything stays as it was
        note(job, f"Couldn't rework the skit: {e}")
        log(job, f"Couldn't rework the skit: {e}")
    finally:
        _release(job)
    if remake:
        advance(job)


def upload_youtube(job: Path) -> None:
    """The Upload to YouTube button, in the background: progress in the log, then the job counts as posted."""
    if not _claim(job):
        return
    try:
        note(job, "")
        import uploader  # the Google libraries load only when someone uploads
        log(job, f"On YouTube: {uploader.upload(job, on_step=lambda text: log(job, text))}")
        _promote(job, "rendered", "done")
    except Exception as e:  # sign-in expired, quota, network: say so; Upload to YouTube again retries
        note(job, f"YouTube upload failed: {e}")
        log(job, f"YouTube upload failed: {e}")
    finally:
        _release(job)


def _phone_copy(job: Path, pin: bool = True) -> None:
    """The phone kit, after the pinned comment is written (pin: the caller is a background job; a page request isn't,
    and never waits on Gemini)."""
    try:  # Gemini down never undoes a finished video; the next rework or rewrite tries again
        if pin:
            pin_comment(job)
    except Exception as e:
        log(job, f"Pinned comment not written: {e}")
    try:  # a full OneDrive must never undo a finished video
        export_kit(job)
    except Exception as e:
        log(job, f"Phone copy failed: {e}")


def export_kits() -> None:
    """Every finished job's kit (startup): catches videos made while this ran an older version, or OneDrive was off."""
    for job in jobs():
        try:
            if p.get_status(job) in ("rendered", "clips_ready", "done"):
                export_kit(job)
        except Exception as e:  # one bad job folder must not stop the rest
            log(job, f"Phone copy failed: {e}")


def stalled(job: Path) -> bool:
    action = p.next_action(job)
    if action == "await_post" and (job / "episode.json").exists():  # a rendered episode owing its Shorts or its record
        import episode_shorts
        return episode_shorts.missing(job) or unrecorded(job)
    return action in ("make_scenes", "make_images", "render", "transcribe", "pick_moments", "cut_clips") or (
        action == "await_script" and not (job / "script.txt").exists())


def unfinished(job: Path) -> bool:
    """Stalled, or waiting at an approval that advance now gives by itself (jobs from before that)."""
    return stalled(job) or p.next_action(job) in ("await_script", "await_images")


RESUME_GAP = 0.5  # seconds between resumed jobs: the better one claims its drawing turn first


def resume_all() -> None:
    """Continue every unfinished job (startup recovery and the daily run), except cancelled ones, each in its own
    thread so one renders while the next draws. Started best viral score first, a moment apart, so they reach the
    drawing turn (_wait_to_draw) in that order."""
    for job in sorted(jobs(), key=lambda j: -(p.viral(j) or 0)):
        try:
            if unfinished(job) and read_note(job) != CANCELLED_NOTE:
                start(advance, job)
                time.sleep(RESUME_GAP)
        except Exception as e:  # one broken job folder must not block the rest
            note(job, f"Skipped: {e}")


ARCHIVE_DAYS = 30  # posted videos stay in the archive this long, then are deleted


def posted_at(job: Path) -> float:
    """When it was marked posted: its status file last changed then."""
    return (job / "status").stat().st_mtime


def purge_archive(now: float | None = None) -> None:
    """Deletes posted videos ARCHIVE_DAYS after they were posted, files and all."""
    cutoff = (now or time.time()) - ARCHIVE_DAYS * 86400
    for job in jobs():
        try:
            if p.get_status(job) == "done" and posted_at(job) < cutoff:
                delete(job)
        except OSError:
            pass  # deleted meanwhile


def daily() -> None:
    """Every day: delete archived videos past ARCHIVE_DAYS and finish unfinished jobs (e.g. ones a quota stopped);
    once a week, rewrite each channel's niche. The week's batch is made on GitHub with this PC off (batch.py,
    .github/workflows/weekly.yml)."""
    purge_archive()
    resume_all()
    weekly_niches()


def daily_due(now: datetime, last: str, daily_time: str) -> bool:
    hour, minute = map(int, daily_time.split(":"))
    return f"{now:%Y-%m-%d}" != last and (now.hour, now.minute) >= (hour, minute)


def parse_daily_time(value: str | None) -> str:
    """24h H:MM or HH:MM -> zero-padded HH:MM; None or blank -> 09:00."""
    v = (value or "").strip() or "09:00"
    m = re.fullmatch(r"([0-9]{1,2}):([0-9]{2})", v)
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        raise ValueError(f"DAILY_TIME must be HH:MM (24h), got {value!r}")
    return f"{int(m[1]):02d}:{m[2]}"


def stay_awake(busy: bool) -> None:
    """While a video is being made (or waits its turn), Windows may not sleep; otherwise its own sleep timer
    applies, so the PC can turn off when nothing is pending. Per thread: the scheduler's, which lives on."""
    if os.name == "nt":
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x1 if busy else 0))  # CONTINUOUS | SYSTEM


def scheduler(stop: threading.Event) -> None:
    """Run daily() once per day at or after DAILY_TIME, so a PC that was off still gets its run; every pass,
    keep the PC awake only while a job is busy."""
    while not stop.is_set():
        try:  # nothing in a pass may kill the thread; the console shows why
            with _lock:
                busy = bool(BUSY)
            stay_awake(busy)
            daily_time = parse_daily_time(os.environ.get("DAILY_TIME"))
            marker = p.JOBS / ".last_daily"
            last = marker.read_text(encoding="utf-8").strip() if marker.exists() else ""
            now = datetime.now()
            if daily_due(now, last, daily_time):
                p.JOBS.mkdir(parents=True, exist_ok=True)
                marker.write_text(f"{now:%Y-%m-%d}", encoding="utf-8")  # first, so a crash can't rerun it today
                daily()
        except Exception:
            traceback.print_exc()
        stop.wait(SCHEDULER_INTERVAL)
