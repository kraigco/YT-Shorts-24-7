"""Roommate Wars renderer: a skit (skit.py) and one wav per line become a vertical Short. Our code draws the stickmen
(stickman.py) over one AI-drawn background per location, cutting to an AI-drawn insert of the prop a line shows, with
captions in the speaker's color, original sound effects (sfx.py) and the comedy music, then pipeline.add_whooshes
levels it to -14 LUFS like the Lantern Shorts.

`python skit_video.py --scene channels/skits/test_scene.json --voices out/voice-trial/pocket --out out/test-scene-pocket`
renders the test scene from ready-made line wavs (01.wav, 02.wav, ...); without --voices the lines are spoken first."""
import argparse
import functools
import math
import random
import subprocess
import zlib
from pathlib import Path

import cairo
import numpy as np
import scipy.io.wavfile
from scipy.signal import resample_poly

import pipeline
import sfx
import stickman
from stickman import SHOULDER, Pose, draw_character

FPS, W, H, GAP, FREEZE, MIN_LINE = 24, 1080, 1920, 0.15, 0.5, 0.4
STYLE = "Flat simple 2D cartoon background, muted colors, clean thick outlines, empty scene with no people, vertical."
PROP_STYLE = ("Flat simple 2D cartoon illustration, muted colors, clean thick outlines, a close-up insert shot of one "
              "object, no people, no text or lettering, vertical.")
BACKDROP = (0x5B / 255, 0x65 / 255, 0x77 / 255)  # when a location has no image
CAPTION_SIZE, REVEAL_SIZE, CAPTION_Y, CAPTION_FONT = 96, 134, 1190, "Arial Black"
# Actions that get a two-shot when someone else is in the skit: pointing needs its target in frame, the rest the body.
WHOLE_BODY = {"walk_in", "walk_out", "fall", "jump", "point", "sneak", "pull", "push"}
# Close-up: the head sits above the caption (head 520-1030 px, caption around 1190). Two-shot: whole bodies, the arms
# (a point, a push) above a 2-line caption. Insert: the speaker beside the prop, his arms at its height, 0.45 H.
CLOSE_FEET, CLOSE_TALL, FACE_Y = 1.12 * H, 0.85 * H, 0.4 * H
TWO_FEET, TWO_TALL, FALL_TALL, TWO_X = 0.8 * H, 0.42 * H, 0.36 * H, 0.2 * W
INSERT_ARMS, INSERT_X = 0.45 * H, 0.32 * W  # TWO_X, INSERT_X: feet from the centre, unless a reach needs other room
ZOOM, MARGIN, CLEAR = 1.25, 20, 40  # the reveal's snap zoom; px kept from the edges, between figures and off the prop
# The zoom's centre per shot: the face, or the arms, which so stay above the caption.
ZOOM_Y = {"close": FACE_Y, "insert": INSERT_ARMS, "two": TWO_FEET + SHOULDER * TWO_TALL}
RATE = 44100
BGM_VOLUME = 0.3  # as the Lantern Shorts: the music sits well under the voices
# Shouted lines and stings peak far above the talk; squeezing them first lets add_whooshes' limiter reach -14 LUFS
# instead of stopping near -16, and evens the voices on phone speakers.
COMPRESS = "acompressor=threshold=0.08:ratio=4:attack=5:release=150:makeup=2"


def spans(seconds: list[float], freeze_after: int | None = None) -> list[tuple[float, float]]:
    """(start, end) of each line: back to back with GAP between, FREEZE more after the reveal line."""
    out, t = [], 0.0
    for n, s in enumerate(seconds):
        out.append((t, t + s))
        t += s + GAP + (FREEZE if n == freeze_after else 0)
    return out


def line_seconds(wav: Path) -> float:
    return max(MIN_LINE, pipeline.wav_seconds(wav))


VOICE_RMS = 0.12  # every line at the same level: TTS voices differ by 10 dB (Pocket's marius against michael)
TONE_DB = {"shout": 3, "whisper": -6}  # a line's level against VOICE_RMS by its tone (skit.TONES); others 0


def level(x: np.ndarray, tone: str = "normal") -> np.ndarray:
    """One line's voice scaled to VOICE_RMS, moved by its tone's TONE_DB, peaks held under 0.95; silence stays
    silent."""
    rms = float(np.sqrt(np.mean(x ** 2))) if len(x) else 0.0
    if rms < 1e-4:
        return x
    return x * min(VOICE_RMS * 10 ** (TONE_DB.get(tone, 0) / 20) / rms, 0.95 / float(np.abs(x).max()))


def _mono(wav: Path) -> tuple[int, np.ndarray]:
    rate, x = scipy.io.wavfile.read(wav)
    x = x.astype(np.float32) / (32768 if x.dtype == np.int16 else 1)
    return rate, x.mean(axis=1) if x.ndim > 1 else x


def mouth_track(wav: Path, fps: int = FPS) -> list[int]:
    """Mouth per frame from the line's loudness: 2 (open) over half its loudest frame, 1 over 15%, else 0."""
    rate, x = _mono(wav)
    step = rate / fps
    rms = [float(np.sqrt(np.mean(x[int(i * step):int((i + 1) * step)] ** 2) or 0))
           for i in range(math.ceil(len(x) / step))]
    peak = max(rms, default=0)
    if peak < 1e-3:  # silence: the mouth stays shut
        return [0] * len(rms)
    return [2 if r > 0.5 * peak else 1 if r > 0.15 * peak else 0 for r in rms]


def home_sides(skit: dict) -> dict[str, int]:
    """Each speaker's side of the room, -1 left or 1 right, by first line: left, right, left, ... A character stands on
    it and looks across the room from it in every shot, so the cuts read as one conversation."""
    sides = {}
    for ln in skit["lines"]:
        sides.setdefault(ln["who"], 1 if len(sides) % 2 else -1)
    return sides


def shot_plan(skit: dict, shown: frozenset = frozenset()) -> list[dict]:
    """Per line: an insert of the prop it shows when that prop has an image (named in shown), else a two-shot with the
    last other speaker when the action needs the whole body, else a close-up of the speaker; the reveal gets the snap
    zoom."""
    plan, others = [], [ln["who"] for ln in skit["lines"]]
    for n, ln in enumerate(skit["lines"]):
        before = [w for w in others[:n][::-1] if w != ln["who"]]
        after = [w for w in others[n + 1:] if w != ln["who"]]
        partner = (before or after or [None])[0]
        prop = ln.get("show", "")
        kind = "insert" if prop in shown else "two" if ln["do"] in WHOLE_BODY and partner is not None else "close"
        plan.append({"kind": kind, "who": ln["who"], "with": partner if kind == "two" else None,
                     "prop": prop if kind == "insert" else None, "zoom": bool(ln.get("reveal"))})
    return plan


@functools.cache
def reach(who: stickman.Character, action: str) -> tuple[float, float]:
    """How far `who` reaches in front of and behind his feet doing `action`, in heights, the most over two seconds of
    it: measured by drawing him, so whatever stickman.py draws (a push's arms, a pull's lean) is framed right."""
    s = cairo.ImageSurface(cairo.FORMAT_A8, 400, 240)
    ctx = cairo.Context(s)
    for k in range(24):
        stickman.draw_character(ctx, who, Pose("shocked", action, k / 12, 2), 200, 220, 100)
    s.flush()
    ink = np.flatnonzero(np.frombuffer(s.get_data(), np.uint8).reshape(240, s.get_stride())[:, :400].any(axis=0))
    return (ink[-1] + 1 - 200) / 100, (200 - ink[0]) / 100


def _blocking(shot: dict, do: str, side: int, lt: float, seconds: float, me, you=None):
    """A whole-body shot's (speaker's x, his facing, partner's x, feet y, height). Each stands on his side facing the
    centre, where the partner or the prop is; by what each reaches, both stay in frame through the reveal's zoom and
    apart, an insert's speaker off the prop; whoever doesn't fit is drawn smaller."""
    insert = shot["kind"] == "insert"
    half = (W / 2 - MARGIN) / (ZOOM if shot["zoom"] else 1)
    (f, b), (pf, pb) = reach(me, "none" if do == "fall" else do), reach(you, "none") if you else (0.0, 0.0)
    if do == "fall":  # lying down he is a whole height long: he falls backward, his feet sliding to end centred on the
        # floor, the partner clear of them
        start = W / 2 + side * min(INSERT_X, half - b * FALL_TALL) if insert else W / 2
        x = start + (W / 2 - side * FALL_TALL / 2 - start) * min(lt / 0.5, 1) ** 2
        return x, -side, W / 2 - side * min(0.38 * W, half - pb * FALL_TALL), TWO_FEET, FALL_TALL
    if insert:  # the prop stands in the middle
        tall = min(TWO_TALL, (half - CLEAR) / (f + b))
        d_me, d_you = max(f * tall + CLEAR, min(INSERT_X, half - b * tall)), 0.0
    else:
        tall = min(TWO_TALL, (2 * half - CLEAR) / (f + b + pf + pb))
        d_me, d_you = min(TWO_X, half - b * tall), min(TWO_X, half - pb * tall)
        short = (f + pf) * tall + CLEAR - d_me - d_you
        if short > 0:  # too close: the partner steps back as far as the frame lets him, then the speaker
            step = min(short, half - pb * tall - d_you)
            d_me, d_you = d_me + short - step, d_you + step
    x, face = W / 2 + side * d_me, -side
    if do == "walk_in":  # in from his own edge
        x += side * (1 - min(lt / 0.8, 1)) * 0.6 * W
    elif do == "walk_out":  # turns and leaves by it
        x, face = x + side * min(lt / max(seconds, 0.1), 1) * 0.7 * W, side
    return x, face, W / 2 - side * d_you, INSERT_ARMS - SHOULDER * tall if insert else TWO_FEET, tall


def caption_font(ctx, size: float) -> None:
    ctx.select_font_face(CAPTION_FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(size)


def caption_layout(ctx, text: str, size: float, max_px: float = 1000) -> tuple[list[str], float]:
    """The caption's lines and font size: words wrapped inside max_px, the size cut until 3 lines hold it all.
    Characters the caption font can't draw (emoji) are dropped."""
    text = " ".join("".join(c for c in text if ord(c) < 0x2000 or c in "’‘“”—–…").split())
    while True:
        caption_font(ctx, size)
        lines, cur = [], ""
        for word in text.split():
            while ctx.text_extents(word).x_advance > max_px:  # a word wider than the frame: cut it
                k = len(word)
                while k > 1 and ctx.text_extents(word[:k]).x_advance > max_px:
                    k -= 1
                lines += [cur] if cur else []
                cur, lines, word = "", lines + [word[:k]], word[k:]
            trial = f"{cur} {word}".strip()
            if cur and ctx.text_extents(trial).x_advance > max_px:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        lines += [cur] if cur else []
        if len(lines) <= 3 or size <= 40:
            return lines, size
        size *= 0.88


def background_for(where: str, images: dict[str, Path]) -> Path | None:
    """The line's location image, else the first location's, else None (the plain backdrop)."""
    return images.get(where) or next(iter(images.values()), None)


def _drawn(folder: Path, style: str, prompts: dict[str, str]) -> dict[str, Path]:
    """One AI image per name, folder/<name>.png, drawn once (pipeline.draw: this PC or Cloudflare, as the Settings
    switch says)."""
    out = {}
    for name, prompt in prompts.items():
        path = folder / f"{pipeline.slugify(name)}.png"
        if not path.exists():
            folder.mkdir(parents=True, exist_ok=True)
            path.write_bytes(pipeline.draw(f"{style} {prompt}", None))
        out[name] = path
    return out


def backgrounds(job: Path, skit: dict) -> dict[str, Path]:
    """One AI-drawn background per location, job/backgrounds/<name>.png."""
    return _drawn(job / "backgrounds", STYLE, skit.get("locations", {}))


def props(job: Path, skit: dict) -> dict[str, Path]:
    """One AI-drawn insert per prop the lines show (the plastic wrap, the glued stapler), job/props/<name>.png."""
    return _drawn(job / "props", PROP_STYLE, skit.get("props", {}))


def _cover(path: Path | None) -> cairo.ImageSurface:
    """The background scaled to cover the frame, centred; the plain backdrop without an image."""
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    ctx = cairo.Context(s)
    ctx.set_source_rgb(*BACKDROP)
    ctx.paint()
    if path:
        png = path.with_suffix(".cover.png")
        if not png.exists():  # pipeline.draw may give a jpeg or webp; cairo reads png only
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(path), "-vf",
                            f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}", str(png)], check=True)
        ctx.set_source_surface(cairo.ImageSurface.create_from_png(str(png)), 0, 0)
        ctx.paint()
    return s


def _blinks(name: str, total: float) -> list[float]:
    """Blink start times, every 2 to 5 s, the same on every render."""
    rng, t, out = random.Random(zlib.crc32(name.encode())), 0.0, []
    while t < total:
        t += rng.uniform(2, 5)
        out.append(t)
    return out


def _caption(ctx, text: str, size: float, color) -> None:
    lines, size = caption_layout(ctx, text, size)
    caption_font(ctx, size)
    step = size * 1.1
    for k, t in enumerate(lines):
        y = CAPTION_Y + (k - (len(lines) - 1) / 2) * step
        ctx.move_to(W / 2 - ctx.text_extents(t).x_advance / 2, y + size * 0.35)
        ctx.text_path(t)
    ctx.set_source_rgb(0, 0, 0)
    ctx.set_line_width(20)  # a 10 px outline: half the stroke sits under the fill
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.stroke_preserve()
    ctx.set_source_rgb(*color)
    ctx.fill()


def _frames(skit: dict, cast: dict, images: dict[str, Path], prop_images: dict[str, Path],
            times: list[tuple[float, float]], mouths: list[list[int]]):
    """Yields each frame's BGRx bytes."""
    lines, plan, sides = skit["lines"], shot_plan(skit, frozenset(prop_images)), home_sides(skit)
    total = times[-1][1]
    covers = {}
    blinks = {name: _blinks(name, total) for name in cast}
    last_face = {}
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    ctx = cairo.Context(s)
    for f in range(round(total * FPS)):
        t = f / FPS
        n = max(i for i, (a, _) in enumerate(times) if a <= t + 1e-9)  # the line on screen, held through its gap
        a, b = times[n]
        lt = min(t, b) - a  # a frozen reveal holds its last frame
        ln, shot = lines[n], plan[n]
        for ln2 in lines[:n]:
            last_face[ln2["who"]] = ln2["face"]
        insert = shot["kind"] == "insert"
        bg = prop_images[shot["prop"]] if insert else background_for(ln.get("where", ""), images)
        if bg not in covers:
            covers[bg] = _cover(bg)
        ctx.identity_matrix()
        if shot["zoom"]:  # the reveal: a snap zoom
            z, cy = 1 + (ZOOM - 1) * min(lt / 0.2, 1), ZOOM_Y[shot["kind"]]
            ctx.translate(W / 2, cy)
            ctx.scale(z, z)
            ctx.translate(-W / 2, -cy)
        ctx.set_source_surface(covers[bg], 0, 0)
        ctx.paint()
        frame = int(lt * FPS)
        mouth = mouths[n][frame] if t <= b and frame < len(mouths[n]) else 0
        blink = lambda who: any(0 <= t - s0 < 3 / FPS for s0 in blinks.get(who, ()))
        who, side = ln["who"], sides[ln["who"]]
        if shot["kind"] == "close":  # looking across the room, from his own side
            draw_character(ctx, cast[who][0], Pose(ln["face"], ln["do"], lt, mouth, blink(who), -side),
                           W / 2, CLOSE_FEET, CLOSE_TALL)
        else:
            partner = shot["with"]
            x_me, face, x_you, feet, tall = _blocking(shot, ln["do"], side, lt, b - a, cast[who][0],
                                                      cast[partner][0] if partner else None)
            if partner:  # he faces the speaker from the other side, even when it's his home side too
                draw_character(ctx, cast[partner][0], Pose(last_face.get(partner, "neutral"), "none", lt, 0,
                                                            blink(partner), side), x_you, feet, tall)
            draw_character(ctx, cast[who][0], Pose(ln["face"], ln["do"], lt, mouth, blink(who), face), x_me, feet, tall)
        ctx.identity_matrix()
        _caption(ctx, ln["say"], REVEAL_SIZE if ln.get("reveal") else CAPTION_SIZE, cast[ln["who"]][0].color)
        s.flush()
        yield bytes(s.get_data())


def _music(seconds: float, seed: str) -> np.ndarray:
    """A comedy track from the bgm folder, looped to the length; silence when there is none."""
    tracks = sorted(pipeline.bgm_folder().glob("comedy_*.mp3"))
    n = int(seconds * RATE)
    if not tracks:
        return np.zeros(n, np.float32)
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(tracks[zlib.crc32(seed.encode()) % len(tracks)]),
                          "-f", "f32le", "-ac", "1", "-ar", str(RATE), "-"], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32)
    return np.tile(x, n // max(len(x), 1) + 1)[:n] if len(x) else np.zeros(n, np.float32)


def _mix(skit: dict, wavs: list[Path], times: list[tuple[float, float]], seed: str) -> np.ndarray:
    """Voices at their lines' starts, each line's sound effect (line 1 always has one), a sting on the reveal's freeze,
    and the music under it all, hard-cut at the end so the Short loops back to the opening."""
    total = times[-1][1]
    out = BGM_VOLUME * _music(total, seed)

    def put(x: np.ndarray, at: float) -> None:
        i = int(at * RATE)
        k = min(len(x), len(out) - i)
        if k > 0:
            out[i:i + k] += x[:k]

    for n, (ln, w, (a, b)) in enumerate(zip(skit["lines"], wavs, times)):
        rate, x = _mono(w)
        g = math.gcd(RATE, rate)
        put(level(resample_poly(x, RATE // g, rate // g), ln.get("tone", "normal")).astype(np.float32), a)
        put(sfx.sound(ln.get("sfx") or ("sting" if n == 0 else "")), a)
        if ln.get("reveal"):
            put(sfx.sound("sting"), b)
    peak = np.abs(out).max(initial=0)
    return out / peak * 0.98 if peak > 0.98 else out


def render_skit(job: Path, skit: dict, cast: dict, wavs: list[Path], say=None,
                images: dict[str, Path] | None = None, prop_images: dict[str, Path] | None = None) -> Path:
    """job/video.mp4 from the skit and one wav per line. images: location -> background, prop_images: prop -> insert
    (each drawn when None)."""
    say = say or (lambda text: None)
    images = backgrounds(job, skit) if images is None else images
    prop_images = props(job, skit) if prop_images is None else prop_images
    reveal = next((n for n, ln in enumerate(skit["lines"]) if ln.get("reveal")), None)
    times = spans([line_seconds(w) for w in wavs], freeze_after=reveal)
    mix, raw = job / "mix.wav", job / "raw.mp4"
    scipy.io.wavfile.write(mix, RATE, (_mix(skit, wavs, times, job.name) * 32767).astype(np.int16))
    say("Drawing the frames…")
    ff = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr0", "-s", f"{W}x{H}",
                           "-r", str(FPS), "-i", "-", "-i", str(mix), "-c:v", "libx264", "-preset", "veryfast",
                           "-crf", "20", "-pix_fmt", "yuv420p", "-af", COMPRESS, "-c:a", "aac", "-b:a", "192k",
                           "-shortest", str(raw)],
                          stdin=subprocess.PIPE)
    try:
        for frame in _frames(skit, cast, images, prop_images, times, [mouth_track(w) for w in wavs]):
            ff.stdin.write(frame)
    finally:
        ff.stdin.close()
        ff.wait()
    if ff.returncode != 0:
        raise RuntimeError("ffmpeg failed encoding the skit")
    say("Leveling the sound…")
    video = job / "video.mp4"
    pipeline.add_whooshes(raw, [], video)
    raw.unlink()
    mix.unlink()
    return video


def skit_thumbnail(job: Path, skit: dict, cast: dict, images: dict[str, Path] | None = None,
                   prop_images: dict[str, Path] | None = None) -> Path:
    """job/thumbnail.jpg: the reveal's speaker close up, with the reveal face, on the prop the reveal shows (else its
    location), and the skit's 2 to 4 thumb words big in the top third."""
    images = backgrounds(job, skit) if images is None else images
    prop_images = props(job, skit) if prop_images is None else prop_images
    ln = next((x for x in skit["lines"] if x.get("reveal")), skit["lines"][-1])
    s = _cover(prop_images.get(ln.get("show", "")) or background_for(ln.get("where", ""), images))
    ctx = cairo.Context(s)
    draw_character(ctx, cast[ln["who"]][0], Pose(ln["face"], "none", 0, 2), W / 2, 1.3 * H, 0.95 * H)
    lines, size = caption_layout(ctx, skit.get("thumb", "").upper(), 150, 980)
    caption_font(ctx, size)
    for k, t in enumerate(lines):
        ctx.move_to(W / 2 - ctx.text_extents(t).x_advance / 2, 330 + k * size * 1.05)
        ctx.text_path(t)
    ctx.set_source_rgb(0, 0, 0)
    ctx.set_line_width(24)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.stroke_preserve()
    ctx.set_source_rgb(1, 1, 1)
    ctx.fill()
    png, jpg = job / "thumbnail.png", job / "thumbnail.jpg"
    s.write_to_png(str(png))
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(png), "-q:v", "2", str(jpg)], check=True)
    png.unlink()
    return jpg


def main(argv: list[str] | None = None) -> int:
    import skit as sk
    import voices
    pipeline.load_env()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--scene", type=Path, required=True, help="a skit JSON file")
    ap.add_argument("--voices", type=Path, help="a folder of ready-made line wavs, 01.wav, 02.wav, ...")
    ap.add_argument("--out", type=Path, required=True, help="the folder for video.mp4 and thumbnail.jpg")
    args = ap.parse_args(argv)
    cast = sk.load_cast(pipeline.ROOT / "channels" / "skits" / "cast.json")
    skit = sk.parse_skit(args.scene.read_text(encoding="utf-8"), cast)
    args.out.mkdir(parents=True, exist_ok=True)
    if args.voices:
        wavs = sorted(args.voices.glob("*.wav"))[:len(skit["lines"])]
    else:
        (args.out / "lines").mkdir(exist_ok=True)
        wavs = [voices.speak(ln["say"], cast[ln["who"]][1], ln["face"], args.out / "lines" / f"{n:02d}.wav",
                             ln["tone"]) for n, ln in enumerate(skit["lines"], 1)]
    images, prop_images = backgrounds(args.out, skit), props(args.out, skit)
    print(render_skit(args.out, skit, cast, wavs, print, images, prop_images))
    print(skit_thumbnail(args.out, skit, cast, images, prop_images))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
