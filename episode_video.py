"""A long-form episode on screen (docs/superpowers/specs/2026-10-31-long-form-episodes-design.md, "Making an
episode"): the season's 16:9 pictures, the new ones looked at by Gemini in one request; the episode drawn by
skit_video.py in a child process at 1920x1080 (SKIT_PROFILE=landscape, so the dashboard's vertical Shorts never
change), its music changing mood with each part; episode_motion.py's cards, subtitles and end screen over it, or
burned-in subtitles when HyperFrames fails; its YouTube chapter marks; and its 1280x720 thumbnail."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import cairo

import channels
import episode
import episode_motion as em
import motion
import pipeline as p
import series
import skit_video as sv
from clips import ass_time
from stickman import Pose, draw_character

# skit_video's picture styles worded for 16:9 (its own stay vertical, for the Shorts): Roommate Wars' rooms and both
# channels' inserts. Lantern's places are outdoors or anywhere: PLACE_STYLE, never a room. The cast are stickmen
# drawn over them, so no picture shows a person or a face; only an insert of the creature shows its head.
STYLE = sv.STYLE.replace("vertical", "wide 16:9").replace("no people", "no people and no faces")
PROP_STYLE = sv.PROP_STYLE.replace("vertical", "wide 16:9").replace("no people", "no people, no human faces")
PLACE_STYLE = ("Flat simple 2D cartoon background, muted night colors, clean thick outlines, an empty place with no "
               "people and no faces, wide 16:9. Seen at standing eye level, the ground filling the lower third from "
               "edge to edge, the near ground open and empty.")
LOOK = """Each picture below, in order, was drawn for these words:
{items}
A picture is wrong when it misses its subject, has any text, letters or numbers in it, or shows a person or a
realistic, photo-like human face (a drawn creature its words name may show; a background is an empty place).
Return only JSON: {{"wrong": [the numbers of the wrong pictures]}}, with "wrong": [] when every one is right."""
AROUND = {"shorts": ("tense", "mystery"), "skit": ("comedy", "comedy")}  # the cold open's and the closing's music
MIN_MARK = 10  # s: YouTube's shortest chapter
SLOWEST = 12  # x real time HyperFrames may take on an episode (~6 measured, beside the dashboard's renders)
# The fallback subtitles: the Shorts' caption style on a 1920x1080 frame, in episode_motion's band under the feet,
# wrapped at the frame's margins.
SUBS_HEAD = p.CAPTIONS_HEAD.replace("PlayResX: 1080\nPlayResY: 1920", "PlayResX: 1920\nPlayResY: 1080")
SUB_AT = r"{\pos(960,995)\q0\fs72\bord6\shad3\blur1}"
THUMB = (1280, 720)


def _creature(props: dict[str, str], season: dict) -> dict[str, str]:
    """Lantern's inserts, each that shows the creature with the season's one description of it, so it looks the same
    in every insert. One shows it when its name or prompt says "creature" or the legend's full name (the title after
    "Survive the", or its article's): never a word of it alone, as "Bray Road" in the Beast of Bray Road is a place."""
    looks = season.get("creature", "")
    names = [n.lower() for n in ("creature", re.sub(r"^survive the\s+", "", season["title"], flags=re.IGNORECASE),
                                 season.get("source", "")) if n]
    # ponytail: an insert of only its eyes ("red eyes in the trees") slips by; the episode prompt asks for the words
    return {name: f"{prompt} {looks}" if looks and looks not in prompt and any(
        n in f"{name} {prompt}".lower() for n in names) else prompt for name, prompt in props.items()}


def _wrong(new: list[tuple[Path, str, bool]]) -> set[int]:
    """Gemini's one look at every new picture, (path, prompt, background) each, in a single request as
    pipeline.check_images sends a Short's: the indices of those that miss their subject, have text, or show a person
    or a realistic human face. A Gemini error (quota, down, a broken reply) keeps them all, unlooked."""
    if not new:
        return set()
    try:
        jpgs = [subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-vf", "scale=384:-2", "-frames:v",
                                "1", "-c:v", "mjpeg", "-q:v", "5", "-f", "image2pipe", "-"],
                               capture_output=True, check=True).stdout for path, _, _ in new]
        items = "\n".join(f'{k}. {"a background, an empty place: " if bg else ""}"{prompt}"'
                          for k, (_, prompt, bg) in enumerate(new, 1))
        verdict = json.loads(series.FENCE.sub("", p.gemini(LOOK.format(items=items), json_mode=True, images=jpgs)))
        wrong = verdict.get("wrong") if isinstance(verdict, dict) else None
        return {k - 1 for k in wrong if type(k) is int and 1 <= k <= len(new)} if isinstance(wrong, list) else set()
    except Exception:  # quota, Gemini down, a broken reply: kept as drawn
        return set()


def _draw(name: str, prompt: str) -> bytes:
    """pipeline.draw at WIDE; a picture Cloudflare's safety filter flags gets a new seed, then the gentler prompt, as
    the Shorts' scenes do (pipeline.gen_images); flagged 3 times, the job stops, naming it."""
    for attempt in range(3):
        try:
            return p.draw(prompt + (p.GENTLER if attempt == 2 else ""), None, p.WIDE)
        except p.Flagged as e:
            if attempt == 2:
                raise RuntimeError(f"Cloudflare's safety filter blocked the picture of {name!r} 3 times; "
                                   "press Retry") from e


def season_images(folder: Path, ep: dict) -> tuple[dict[str, Path], dict[str, Path]]:
    """The episode's backgrounds (its locations: Lantern's in PLACE_STYLE, its season having an article; Roommate
    Wars' rooms in STYLE) and inserts (its props), <name>.png at pipeline.WIDE in the season folder (backgrounds/,
    props/), so each place is drawn once a season. The new ones get one Gemini look between them (_wrong), and each
    it calls wrong is drawn again, once, never looked at again."""
    season = series.load(folder)
    out, new = [], []
    for sub, style, prompts, background in (
            (folder / "backgrounds", PLACE_STYLE if season.get("source") else STYLE, ep["locations"], True),
            (folder / "props", PROP_STYLE, _creature(ep["props"], season), False)):
        paths = {}
        for name, prompt in prompts.items():
            path = paths[name] = sub / f"{p.slugify(name)}.png"
            if not path.exists():
                sub.mkdir(parents=True, exist_ok=True)
                path.write_bytes(_draw(name, f"{style} {prompt}"))
                new.append((path, name, f"{style} {prompt}", prompt, background))
        out.append(paths)
    for k in sorted(_wrong([(path, prompt, background) for path, _, _, prompt, background in new])):
        path, name, full, _, _ = new[k]
        path.write_bytes(_draw(name, full))
    return out[0], out[1]


def timings(wavs: list[Path], ep: dict) -> list[tuple[float, float]]:
    """Each line's (start, end) s from its voice, back to back with skit_video's gap: no reveal freeze, as an
    episode's chapters each have one."""
    if len(wavs) != len(ep["lines"]):
        raise ValueError(f"{len(wavs)} voices for {len(ep['lines'])} lines")
    return sv.spans([sv.line_seconds(w) for w in wavs])


def voice_times(job: Path, ep: dict) -> list[tuple[float, float]] | None:
    """timings from the episode job's voices (lines/NN.wav); None until every line is voiced."""
    wavs = [job / "lines" / f"{i:02d}.wav" for i in range(1, len(ep["lines"]) + 1)]
    return timings(wavs, ep) if all(w.exists() for w in wavs) else None


def _starts(ep: dict, times) -> list[float]:
    """Each part's start s: the cold open (0), each chapter, the closing."""
    return [next(times[i][0] for i, ln in enumerate(ep["lines"]) if ln["chapter"] == c)
            for c in range(len(ep["chapters"]) + 2)]


def chapter_marks(ep: dict, times) -> list[tuple[float, str]]:
    """The episode's YouTube chapters, (start s, name): the cold open at 0, then "Day 9: <title>" per chapter. A mark
    under MIN_MARK s before the next merges into it (the last, before the end, into the one before), and fewer than 3
    are none: YouTube shows chapters only when there are 3 or more, each 10 s or longer."""
    out = []
    for t, name in zip(_starts(ep, times), ["Cold open"] + [f"{c['day'].capitalize()}: {c['title']}"
                                                             for c in ep["chapters"]]):
        if out and t - out[-1][0] < MIN_MARK:
            out[-1] = (out[-1][0], name)
        else:
            out.append((t, name))
    if len(out) > 1 and times[-1][1] - out[-1][0] < MIN_MARK:
        out.pop()
    return out if len(out) >= 3 else []


def subtitles_ass(ep: dict, times, wavs: list[Path], lantern: bool, cast: dict) -> str:
    """Burned-in subtitles for when the motion graphics fail: each line's words in episode_motion's cards of 2-7, each
    from its first word until the next, the last held into the gap; Lantern's in capitals, a skit's in its speaker's
    colour."""
    events = []
    for n, (ln, (a, b)) in enumerate(zip(ep["lines"], times)):
        words = sv.printable(ln["say"].upper() if lantern else sv.capitalized(ln["say"], cast)).split()
        t, cards = em.word_times(words, a, b, wavs[n]), em.chunks(words)
        hold = min(b + p.LINGER, times[n + 1][0]) if n + 1 < len(times) else b
        rgb = cast[ln["who"]][0].color
        colour = "" if lantern else r"{\c&H%02X%02X%02X&}" % tuple(round(c * 255) for c in rgb[::-1])  # BGR
        for j, card in enumerate(cards):
            text = " ".join(words[i] for i in card)
            text = text.replace("\\", "\\" + chr(0x2060)).replace("{", r"\{").replace("}", r"\}")  # as captions_ass
            events.append(f"Dialogue: 0,{ass_time(a if j == 0 else t[card[0]])},"
                          f"{ass_time(t[cards[j + 1][0]] if j + 1 < len(cards) else hold)},Word,,0,0,0,,"
                          f"{SUB_AT}{colour}{text}\n")
    return SUBS_HEAD + "".join(events)


def render_episode(job: Path, ep: dict, key: str, wavs: list[Path], images: dict[str, Path], props: dict[str, Path],
                   say, cancelled) -> Path:
    """job/video.mp4: ep (episode.parse_episode's) drawn at 1920x1080 by `skit_video.py --plain` in a child process
    (Cancel kills it), the music turning to each part's mood, then episode_motion's cards, subtitles and end screen
    over it; burned-in subtitles instead when HyperFrames fails or isn't set up. key: the channel. However it ends,
    only the voices and pictures stay: plain.json, plain.mp4, motion/ and every half-made file are removed."""
    _, season = series.season_of(job)
    n = json.loads((job / "episode.json").read_text(encoding="utf-8"))["n"]
    kind, cast = channels.get(key).kind, series.cast(key)
    times = timings(wavs, ep)
    opening, closing = AROUND[kind]
    plain, video, folder = job / "plain.mp4", job / "video.mp4", job / "motion"
    try:
        (job / "plain.json").write_text(json.dumps({
            "cast": key, "skit": episode.as_skit(ep), "wavs": [str(w) for w in wavs], "times": times,
            "images": {k: str(v) for k, v in images.items()}, "props": {k: str(v) for k, v in props.items()},
            "chapters": _starts(ep, times), "moods": [opening, *(c["mood"] for c in ep["chapters"]), closing],
            "end_at": max(0.0, times[-1][1] - em.END)},  # the end screen's start: the cast keeps right of it
            ensure_ascii=False), encoding="utf-8")
        say("Drawing the episode's frames…")
        proc = p.run_cmd([sys.executable, str(p.ROOT / "skit_video.py"), "--plain", str(job)], cancelled,
                         cwd=p.ROOT, env={**os.environ, "SKIT_PROFILE": "landscape"}, text=True, encoding="utf-8",
                         errors="replace")
        if proc.returncode != 0 or not plain.exists():
            raise RuntimeError(f"Drawing the episode failed: {(proc.stderr or proc.stdout).strip()[-500:]}")
        if motion.ready() and os.environ.get("MOTION", "on") != "off":
            try:
                say("Adding the motion graphics…")
                motion.project(folder, em.page(ep, times, kind, season["title"], n, season["episodes_planned"],
                                               cast=cast, wavs=wavs), plain)
                motion.render(folder, video, sv.FPS, cancelled, timeout=max(motion.TIMEOUT, SLOWEST * times[-1][1]))
                return video
            except p.Cancelled:
                raise
            except Exception as e:
                say(f"Motion graphics failed, plain subtitles instead: {(str(e) or type(e).__name__)[:200]}")
        say("Burning in the subtitles…")
        (job / "subtitles.ass").write_text(subtitles_ass(ep, times, wavs, kind == "shorts", cast), encoding="utf-8")
        proc = p.run_cmd(["ffmpeg", "-loglevel", "error", "-y", "-i", plain.name, "-vf", "subtitles=subtitles.ass",
                          "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "copy",
                          "-movflags", "+faststart", "video.part.mp4"],  # relative (cwd=job): no drive colon to escape
                         cancelled, cwd=job, text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg failed: {proc.stderr.strip()[-500:]}")
        os.replace(job / "video.part.mp4", video)
        return video
    finally:  # with the child's own (mix.wav, raw.mp4) and motion.render's when Cancel cut them short
        for name in ("plain.json", "plain.mp4", "mix.wav", "raw.mp4", "subtitles.ass", "video.part.mp4",
                     "video.hf.mp4"):
            (job / name).unlink(missing_ok=True)
        shutil.rmtree(folder, ignore_errors=True)


def _text(ctx, text: str, x: float, y: float, size: float) -> None:
    """One line of white Arial Black over a black outline, centred on (x, y)."""
    sv.caption_font(ctx, size)
    ctx.move_to(x - ctx.text_extents(text).x_advance / 2, y + size * 0.35)
    ctx.text_path(text)
    ctx.set_source_rgb(0, 0, 0)
    ctx.set_line_width(size / 5)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.stroke_preserve()
    ctx.set_source_rgb(1, 1, 1)
    ctx.fill()


def episode_thumbnail(job: Path, ep: dict, season: dict, n: int, images: dict[str, Path]) -> Path:
    """job/thumbnail.jpg, 1280x720: the episode's first location, the season's hero big on the left with the hook's
    face, pointing at ep["thumb"] in large words on the right, and a badge: Lantern's first DAY (the survival count),
    Roommate Wars' EP. n."""
    w, h = THUMB
    key = channels.job_channel(job).key
    first, png = ep["lines"][0], job / "thumbnail.png"
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, w, h)
    ctx = cairo.Context(s)
    ctx.set_source_rgb(*sv.BACKDROP)
    ctx.paint()
    if bg := sv.background_for(first.get("where", ""), images):  # cairo reads png only; draw may give jpeg or webp
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(bg), "-vf",
                        f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}", str(png)], check=True)
        ctx.set_source_surface(cairo.ImageSurface.create_from_png(str(png)), 0, 0)
        ctx.paint()
    shade = cairo.LinearGradient(0.3 * w, 0, w, 0)  # the words' side darker
    shade.add_color_stop_rgba(0, 0, 0, 0, 0)
    shade.add_color_stop_rgba(1, 0, 0, 0, 0.6)
    ctx.set_source(shade)
    ctx.paint()
    draw_character(ctx, series.cast(key)[season["hero"][0]][0], Pose(first["face"], "point", 1.0, 2),
                   0.22 * w, 1.25 * h, h)
    lines, size = sv.caption_layout(ctx, ep["thumb"].upper(), 140, 0.5 * w)
    for k, line in enumerate(lines):
        _text(ctx, line, 0.71 * w, 0.55 * h + (k - (len(lines) - 1) / 2) * size * 1.05, size)
    badge = ep["chapters"][0]["day"] if channels.get(key).kind == "shorts" else f"EP. {n}"
    sv.caption_font(ctx, 64)
    bw = ctx.text_extents(badge).x_advance + 60
    ctx.rectangle(w - 40 - bw, 36, bw, 100)
    ctx.set_source_rgb(1.0, 0.71, 0.28)  # lantern amber
    ctx.fill_preserve()
    ctx.set_source_rgb(0, 0, 0)
    ctx.set_line_width(8)
    ctx.stroke()
    _text(ctx, badge, w - 40 - bw / 2, 86, 64)
    s.write_to_png(str(png))
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(png), "-q:v", "2", str(job / "thumbnail.jpg")],
                   check=True)
    png.unlink()
    return job / "thumbnail.jpg"
