"""Roommate Wars renderer: a skit (skit.py) and one wav per line become a vertical Short. Our code draws the stickmen
(stickman.py) over one AI-drawn background per location, cutting to an AI-drawn insert of the prop a line shows, with
captions in the speaker's color, original sound effects (sfx.py) and the comedy music, then pipeline.add_whooshes
levels it to -14 LUFS like the Lantern Shorts. A camera of our own cuts between wides, mediums, close-ups and inserts,
snapping, pushing, tilting and shaking on the action (shot_plan, cuts, camera).

`python skit_video.py --scene channels/skits/test_scene.json --voices out/voice-trial/pocket --out out/test-scene-pocket`
renders the test scene from ready-made line wavs (01.wav, 02.wav, ...); without --voices the lines are spoken first."""
import argparse
import bisect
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
from stickman import R, SHOULDER, Pose, draw_character

FPS, W, H, GAP, FREEZE, MIN_LINE = 24, 1080, 1920, 0.15, 0.5, 0.4
STYLE = ("Flat simple 2D cartoon background, muted colors, clean thick outlines, empty scene with no people, "
         "vertical. Seen at standing eye level from across the room, the floor filling the lower third.")
PROP_STYLE = ("Flat simple 2D cartoon illustration, muted colors, clean thick outlines, a close-up insert shot of one "
              "object, no people, no text or lettering, vertical. The object large in the upper half of the picture.")
BACKDROP = (0x5B / 255, 0x65 / 255, 0x77 / 255)  # when a location has no image
CAPTION_SIZE, REVEAL_SIZE, CAPTION_Y, CAPTION_FONT = 96, 134, 1190, "Arial Black"
# Faces and gesturing hands stay above a 3-line caption (top 1039 px; 983 on the reveal's), legs may pass behind it.
# Two-shot: whole bodies, the arms (a point, a push) at the shoulder line 900. Insert: the speaker beside the prop, his
# arms at its height, 0.45 H.
TWO_FEET = 1400                     # was 0.8 H: the shoulder (point/push arm) line at 900, above every caption
TWO_TALL, FALL_TALL, TWO_X = 0.42 * H, 0.36 * H, 0.2 * W
INSERT_ARMS, INSERT_X = 0.45 * H, 0.32 * W  # TWO_X, INSERT_X: feet from the centre, unless a reach needs other room
# The two-shot/insert snap zoom (was 1.25: x BG_WIDE = 1.27, under the raster's 1.3); px kept from the edges, between
# figures and off the prop.
ZOOM, MARGIN, CLEAR = 1.2, 20, 40
ZOOM_Y = {"insert": TWO_FEET, "two": TWO_FEET + SHOULDER * TWO_TALL}   # the line a zoom holds still
HEAD = -stickman.HEAD_Y             # 0.845: head centre above the feet, in heights
# A single's size: (zoom on TWO_TALL, head y, look room x W); a snap ends at "snap".
SIZES = {"med": (1.45, 560, 0.10), "close": (2.0, 700, 0.03), "snap": (2.6, 620, 0.0)}
FLOOR_X = 0.2                       # floor take: the lying head off centre behind him, x W
BG_WIDE, BG_SINGLE = 1.06, {"med": 1.25, "close": 1.3, "floor": 1.5}  # background zooms: sharp wides, soft singles
BG_SIDE, PARALLAX = 0.3 * W, 0.3    # a single's background centred on his side of the room; its share of his zoom
SNAP_S, SNAP_AFTER = 4 / FPS, {"walk_in": 0.8, "jump": 0.6, "fall": 0.5}  # a snap's length; it waits for the move
PUSH_RATE, PUSH_MAX, PUSH_AFTER, HOOK_PUSH = 0.035, 1.10, 2.4, 0.10
TILT, MAX_TILTS, SHAKE_PX, SHAKE_S, FALL_LAND = 5, 2, 22, 0.3, 0.5
LEAD, MIN_CUT, FLOOR_AT, MIN_TAKE, HOOK_MIN = 0.25, 0.6, 0.7, 0.5, 1.7  # J-cut lead; takes' times, all seconds
MOVING = {"walk_in", "walk_out", "fall", "jump", "sneak"}  # whole-body actions: a two-shot
STILL = MOVING - {"sneak"}          # a two-shot that holds still while the body moves
CHEST = {"shrug", "cross_arms", "laugh", "wave"}  # arms at the chest: a medium
CLOSE_OK = {"none", "facepalm", "think", "hands_up", "shake"}  # fit a close-up
SNAP_OK = CLOSE_OK - {"shake"}
HOOK_TAKE = CLOSE_OK | {"jump"}
FACE_BEATS = {"facepalm", "think", "shake"}
TAKES = {"shocked", "scared", "angry"}
HITS, TAKE_SFX = {"bonk", "crash"}, {"bonk", "crash", "boing", "sting"}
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


def present(skit: dict) -> list[set[str]]:  # TEMP until skit.present lands
    """Who is in the room on each line: everyone from the start but those whose first line is a walk_in, who arrive on
    it; a walk_out leaves after its line; anyone who speaks is back (Gemini forgets entrances)."""
    first = {}
    for ln in skit["lines"]:
        first.setdefault(ln["who"], ln["do"])
    here, out = {w for w, do in first.items() if do != "walk_in"}, []
    for ln in skit["lines"]:
        here.add(ln["who"])
        out.append(set(here))
        if ln["do"] == "walk_out":
            here.discard(ln["who"])
    return out


def screen_side(sides: dict[str, int], who: str, partner: str | None) -> int:
    """who's side of the frame talking with partner: his home side, unless they share it and he came later."""
    s, order = sides[who], list(sides)
    return -s if partner and sides.get(partner) == s and order.index(who) > order.index(partner) else s


def shot_plan(skit: dict, shown: frozenset = frozenset()) -> list[dict]:
    """Per line, by code alone: an insert of the prop it shows when that prop has an image (named in shown); a two-shot
    for whole-body actions, a point at someone or the reveal; else a close-up for a face beat, a medium for the rest,
    varied so a cut never jumps on one face, with a wide to establish and after three singles. Then its move (snap,
    push, the hook's push-in), Dutch tilt and shakes."""
    lines, here, sides, plan, tilts = skit["lines"], present(skit), home_sides(skit), [], 0
    for n, ln in enumerate(lines):
        who, do, face, reveal = ln["who"], ln["do"], ln["face"], ln.get("reveal", False)
        prev = plan[-1] if plan else None
        partner = next((l["who"] for l in lines[:n][::-1] + lines[n + 1:] if l["who"] != who
                        and l["who"] in here[n] and l.get("where") == ln.get("where")), None)
        prop = ln.get("show", "")
        if prop in shown and (reveal or not prev or prev["prop"] != prop):
            kind = "insert"
        elif do in MOVING or do in ("pull", "push") or (partner and (do == "point" or reveal)):
            kind = "two"
        elif reveal:
            kind = "close" if do in SNAP_OK else "med"
        else:
            kind = "close" if do in CLOSE_OK and (do in FACE_BEATS or face != "neutral") else "med"
            if partner and n and (n == 1 or ln.get("where") != lines[n - 1].get("where")):
                kind = "two"                                                     # establishing
            elif prev and prev["who"] == who and prev["kind"] == "insert":
                kind = "close" if do in CLOSE_OK else "med"                      # the prop, then his face
            elif prev and prev["who"] == who and prev["kind"] == kind:           # jump cut: change size
                kind = "med" if kind == "close" else "close" if do in CLOSE_OK else "two" if partner else "med"
            if partner and kind != "two" and len(plan) >= 3 and all(p["kind"] in ("close", "med") for p in plan[-3:]):
                kind = "two"                                                     # a wide after three singles
            if n and lines[n - 1].get("reveal") and prev["reactor"] == who and kind == "close":
                kind = "med"
        reactor = ((lines[0]["who"] if lines[0]["who"] != who and lines[0]["who"] in here[n] else partner)
                   if reveal else None)
        if reveal:
            move = "snap" if kind == "close" or (kind in ("two", "insert") and do != "walk_out") else ""
        elif n == 0:
            move = "hook" if kind == "insert" else "snap" if kind == "close" and do in SNAP_OK else ""
        elif (kind == "close" and do in SNAP_OK and face in TAKES and prev["move"] != "snap"
              and (ln.get("tone") == "shout" or ln.get("sfx") in TAKE_SFX)):
            move = "snap"
        else:
            move = "push" if do == "sneak" else ""
        tilt = (kind in ("close", "med") and (n == 0 or do == "shake" or face == "scared") and tilts < MAX_TILTS
                and not (prev and prev["tilt"]))
        tilts += tilt
        plan.append({"kind": kind, "who": who, "side": screen_side(sides, who, partner), "partner": partner,
                     "reactor": reactor, "with": partner if kind == "two" and do not in ("pull", "push") else None,
                     "prop": prop if kind == "insert" else None, "move": move, "snap_at": SNAP_AFTER.get(do, 0.0),
                     "tilt": tilt, "shake": [FALL_LAND] if do == "fall" else [0.0] if ln.get("sfx") in HITS else []})
    return plan


def cuts(skit: dict, plan: list[dict], times: list[tuple[float, float]]) -> list[tuple[float, dict]]:
    """The edit in time order, (start s, shot): each line's shot (a J-cut starts it LEAD early), a fall's floor take,
    line 1's take on the victim, the reveal's reaction on the sting. shot["line"] is the line it acts."""
    lines, sides, out = skit["lines"], home_sides(skit), []
    for n, (ln, shot, (a, b)) in enumerate(zip(lines, plan, times)):
        start = a
        if (n and shot["kind"] == "close" and ln["do"] == "none" and ln["who"] != lines[n - 1]["who"]
                and not lines[n - 1].get("reveal") and a - LEAD - out[-1][0] >= MIN_CUT):
            start = a - LEAD
        shot = {**shot, "line": n, "dur": b - a, "shake": [s + a - start for s in shot["shake"]]}
        if not shot["move"] and b - start >= PUSH_AFTER and not (shot["kind"] == "two" and ln["do"] in STILL):
            shot["move"] = "push"
        shot["zmax"] = {"snap": ZOOM, "push": PUSH_MAX, "hook": 1 + HOOK_PUSH}.get(shot["move"], 1.0)
        out.append((start, shot))
        single = {**shot, "kind": "close", "with": None, "prop": None, "move": "", "snap_at": 0.0, "tilt": False,
                  "shake": [], "zmax": 1.0}
        if ln["do"] == "fall" and b - a >= FLOOR_AT + MIN_TAKE:
            out.append((a + FLOOR_AT, {**single, "floor": True}))
        elif n == 0 and shot["kind"] == "insert" and ln["do"] in HOOK_TAKE and b - a >= HOOK_MIN:
            out.append((a + min(max(0.55 * (b - a), 1.0), b - a - 0.6),
                        {**single, "move": "snap" if ln["do"] in SNAP_OK | {"jump"} else "", "tilt": True}))
        if shot["reactor"]:
            r = shot["reactor"]
            out.append((b, {**single, "who": r, "side": screen_side(sides, r, ln["who"]), "react": True,
                            "face": "shocked" if r == lines[0]["who"] else "smug", "move": "snap", "shake": [0.0]}))
    return out


def _ease(p: float) -> float:
    """Ease-out cubic of p, clamped to 0..1: fast off the mark, settling."""
    return 1 - (1 - min(max(p, 0.0), 1.0)) ** 3


def camera(shot: dict, st: float) -> tuple[float, float, float, float, float]:
    """(e, z, deg, dx, dy) st s into the cut: e 0..1 a close's snap toward SIZES["snap"]; z the zoom about the shot's
    anchor (a two-shot's/insert's snap, a push, the hook); the Dutch tilt; the shake."""
    move = shot["move"]
    e = _ease((st - shot["snap_at"]) / SNAP_S) if move == "snap" else 0.0
    z = (min(1 + PUSH_RATE * st, PUSH_MAX) if move == "push" else 1 + HOOK_PUSH * _ease(st / shot["dur"])
         if move == "hook" else 1 + (ZOOM - 1) * e if move == "snap" and shot["kind"] in ("two", "insert") else 1.0)
    dx = dy = 0.0
    for at in shot["shake"]:
        u = st - at
        if 0 <= u < SHAKE_S:
            d, k = SHAKE_PX * (1 - u / SHAKE_S) ** 2, round(u * FPS)
            dx, dy = dx + d * math.sin(2.3 * k), dy + d * math.cos(3.1 * k)
    return e, z, -TILT * shot["side"] if shot["tilt"] else 0.0, dx, dy


def view(shot: dict, e: float, z: float, deg: float, dx: float, dy: float) -> tuple[cairo.Matrix, cairo.Matrix]:
    """(stage, background) matrices: a two-shot/insert's stage zoomed z about its ZOOM_Y line with the background on
    it at BG_WIDE (one transform: feet stay on the floor, hands on the prop); a single's frame tilted about the centre,
    its soft background zoomed about the speaker's side (the centre when tilted, the bottom on a floor take)."""
    m = cairo.Matrix()
    if shot["kind"] in ("two", "insert"):
        ay = ZOOM_Y[shot["kind"]]
        m.translate(W / 2 + dx, ay + dy)
        m.scale(z, z)
        m.translate(-W / 2, -ay)
        bz, at = BG_WIDE, (W / 2, H / 2)
    else:
        m.translate(W / 2 + dx, H / 2 + dy)
        m.rotate(math.radians(deg))
        m.translate(-W / 2, -H / 2)
        base = SIZES[shot["kind"]][0]
        zoom, floor = (base + (SIZES["snap"][0] - base) * e) * z, shot.get("floor")
        bz = BG_SINGLE["floor" if floor else shot["kind"]] * (1 + PARALLAX * (zoom / base - 1))
        at = (W / 2 if deg else W / 2 + shot["side"] * BG_SIDE, H if floor else 0.45 * H)
    b = cairo.Matrix(*m)
    b.translate(*at)
    b.scale(bz, bz)
    b.translate(-at[0], -at[1])
    return m, b


def place(shot: dict, e: float, z: float) -> tuple[float, float, float, int]:
    """A single's speaker: (x, feet y, height, facing), his head at the size's spot; lying on a floor take."""
    zoom, hy, look = (u + (v - u) * e for u, v in zip(SIZES[shot["kind"]], SIZES["snap"]))
    tall, facing = TWO_TALL * zoom * z, -shot["side"]
    if shot.get("floor"):
        hx = W / 2 - facing * FLOOR_X * W
        return hx + facing * HEAD * tall, hy + R * tall, tall, facing
    return W / 2 - facing * look * W, hy + HEAD * tall, tall, facing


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
    centre, where the partner or the prop is; by what each reaches, both stay in frame through the shot's most zoom
    (zmax: a snap, a push) and apart, an insert's speaker off the prop; whoever doesn't fit is drawn smaller."""
    insert = shot["kind"] == "insert"
    half = (W / 2 - MARGIN) / shot.get("zmax", 1.0)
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


def _cover(path: Path | None, soft: bool = False) -> cairo.ImageSurface:
    """The background scaled to cover the frame, centred; soft, blurred (a single's depth of field, which also hides
    its upscale); the plain backdrop without an image."""
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    ctx = cairo.Context(s)
    ctx.set_source_rgb(*BACKDROP)
    ctx.paint()
    if path:
        png = path.with_suffix(".soft.png" if soft else ".cover.png")
        if not png.exists():  # pipeline.draw may give a jpeg or webp; cairo reads png only
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(path), "-vf",
                            f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
                            + (",gblur=sigma=8" if soft else ""), str(png)], check=True)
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
    """Yields each frame's BGRx bytes: the edit's shot through its camera, under the caption of the line heard."""
    lines = skit["lines"]
    edit = cuts(skit, shot_plan(skit, frozenset(prop_images)), times)
    starts = [s0 for s0, _ in edit]
    total = times[-1][1]
    covers = {}
    blinks = {name: _blinks(name, total) for name in cast}
    last_face = {}
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    ctx = cairo.Context(s)
    for f in range(round(total * FPS)):
        t = f / FPS
        n = max(i for i, (a, _) in enumerate(times) if a <= t + 1e-9)  # the line heard and captioned
        start, shot = edit[bisect.bisect_right(starts, t + 1e-9) - 1]
        m = shot["line"]  # n, or n + 1 during a J-cut
        ln, (a, b) = lines[m], times[m]
        lt, st = max(0.0, min(t, b) - a), t - start  # a frozen reveal holds its last frame
        for ln2 in lines[:m]:
            last_face[ln2["who"]] = ln2["face"]
        e, z, deg, dx, dy = camera(shot, st)
        k = int(lt * FPS)
        mouth = mouths[m][k] if m == n and t <= b and k < len(mouths[m]) and not shot.get("react") else 0
        stage, bgm = view(shot, e, z, deg, dx, dy)
        single = shot["kind"] in ("med", "close")
        path = prop_images[shot["prop"]] if shot["kind"] == "insert" else background_for(ln.get("where", ""), images)
        if (path, single) not in covers:
            covers[path, single] = _cover(path, soft=single)
        ctx.set_matrix(bgm)
        ctx.set_source_surface(covers[path, single], 0, 0)
        ctx.paint()
        ctx.set_matrix(stage)
        blink = lambda who: any(0 <= t - s0 < 3 / FPS for s0 in blinks.get(who, ()))
        who, side = shot["who"], shot["side"]
        if single:  # looking across the room, from his side of the frame
            x, feet, tall, facing = place(shot, e, z)
            pose = (Pose(shot["face"], "none", st, 0, blink(who), facing) if shot.get("react") else
                    Pose(ln["face"], ln["do"], lt, mouth, blink(who), facing))
            draw_character(ctx, cast[who][0], pose, x, feet, tall)
        else:
            partner = shot["with"]
            x_me, face, x_you, feet, tall = _blocking(shot, ln["do"], side, lt, b - a, cast[who][0],
                                                      cast[partner][0] if partner else None)
            if partner:  # he faces the speaker from the other side
                draw_character(ctx, cast[partner][0], Pose(last_face.get(partner, "neutral"), "none", lt, 0,
                                                            blink(partner), side), x_you, feet, tall)
            draw_character(ctx, cast[who][0], Pose(ln["face"], ln["do"], lt, mouth, blink(who), face), x_me, feet, tall)
        ctx.identity_matrix()
        _caption(ctx, lines[n]["say"], REVEAL_SIZE if lines[n].get("reveal") else CAPTION_SIZE,
                 cast[lines[n]["who"]][0].color)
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
    """Voices at their lines' starts, each line's sound effect (line 1 always has one; a fall's bonk or crash as he
    lands), a sting on the reveal's freeze, and the music under it all, hard-cut at the end so the Short loops back to
    the opening."""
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
        put(sfx.sound(ln.get("sfx") or ("sting" if n == 0 else "")),
            a + (FALL_LAND if ln.get("do") == "fall" and ln.get("sfx") in HITS else 0))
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
