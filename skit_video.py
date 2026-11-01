"""Roommate Wars renderer: a skit (skit.py) and one wav per line become a vertical Short. Our code draws the stickmen
(stickman.py) over one AI-drawn background per location, cutting to an AI-drawn insert of the prop a line shows, with
captions in the speaker's color, original sound effects (sfx.py) and the comedy music, then pipeline.add_whooshes
levels it to -14 LUFS like the Lantern Shorts. A camera of our own cuts between wides, mediums, close-ups and inserts,
snapping, pushing, tilting and shaking on the action (shot_plan, cuts, camera).

`python skit_video.py --scene channels/skits/test_scene.json --voices out/voice-trial/pocket --out out/test-scene-pocket`
renders the test scene from ready-made line wavs (01.wav, 02.wav, ...); without --voices the lines are spoken first.
`python skit_video.py --plain <job>` draws a long-form episode's job/plain.json into job/plain.mp4, at 16:9 when run
with SKIT_PROFILE=landscape (episode_video.py)."""
import argparse
import bisect
import functools
import json
import math
import os
import random
import re
import shutil
import subprocess
import zlib
from pathlib import Path

import cairo
import numpy as np
import scipy.io.wavfile
from scipy.signal import resample_poly

import motion
import pipeline
import sfx
import stickman
from skit import present
from stickman import R, SHOULDER, Pose, draw_character

FPS, W, H, GAP, FREEZE, MIN_LINE = 24, 1080, 1920, 0.15, 0.5, 0.4
STYLE = ("Flat simple 2D cartoon background, muted colors, clean thick outlines, empty scene with no people, "
         "vertical. Seen at standing eye level from across a wide room, the floor filling the lower third from wall to "
         "wall, the near floor open and empty, all furniture back against the walls.")
PROP_STYLE = ("Flat simple 2D cartoon illustration, muted colors, clean thick outlines, a close-up insert shot of one "
              "object, no people, no text or lettering, vertical. The object large in the upper half of the picture.")
BACKDROP = (0x5B / 255, 0x65 / 255, 0x77 / 255)  # when a location has no image
CAPTION_SIZE, REVEAL_SIZE, CAPTION_Y, CAPTION_FONT = 96, 134, 1190, "Arial Black"
# Faces and gesturing hands stay above a 3-line caption (top 1039 px; 983 on the reveal's), legs may pass behind it.
# Two-shot: whole bodies, the arms (a point, a push) at the shoulder line 900. Insert: the same marks on the prop's
# picture, cut in INSERT_Z closer, so the feet stay on the floor and the cut reads as a new camera, not a jump.
TWO_FEET = 1400                     # was 0.8 H: the shoulder (point/push arm) line at 900, above every caption
TWO_TALL, FALL_TALL, TWO_X = 0.42 * H, 0.36 * H, 0.2 * W  # TWO_X: feet from the centre, unless a reach needs room
# The two-shot/insert snap zoom (was 1.25: x BG_WIDE = 1.27, under the raster's 1.3); an insert's cut-in; px kept from
# the edges and between figures.
ZOOM, INSERT_Z, MARGIN, CLEAR = 1.2, 1.3, 20, 40
HEAD = -stickman.HEAD_Y             # 0.845: head centre above the feet, in heights
# A single's size: (zoom on TWO_TALL, head y, look room x W); a snap ends at "snap".
SIZES = {"med": (1.45, 560, 0.10), "close": (2.0, 700, 0.08), "snap": (2.6, 620, 0.02)}
SHAKE_LOOK = 0.03                   # a shaking close's look room: its tremble marks need both sides
FLOOR_X = 0.2                       # floor take: the lying head off centre behind him, x W
FLOOR_TOP, FLOOR_FADE = 920, 60     # floor take: the floor's colour fades in under the head (its bottom at 950)
# Episodes are 16:9. episode_video.py renders them in a child process with SKIT_PROFILE=landscape, so the dashboard,
# drawing vertical Shorts meanwhile, never sees these. Subtitles sit in the band under the two-shot's feet; whole
# bodies stand above it. A single sits a third across, its face high enough that Lantern's beanie pom-pom (1.39 head
# radii above the centre) stays inside the frame through a snap's tilt and shake.
PROFILE = os.environ.get("SKIT_PROFILE", "portrait")
if PROFILE == "landscape":
    W, H = 1920, 1080
    CAPTION_Y, CAPTION_SIZE, REVEAL_SIZE = 990, 64, 84
    TWO_FEET = 900
    TWO_TALL, FALL_TALL, TWO_X = 0.62 * H, 0.5 * H, 0.16 * W
    SIZES = {"med": (1.45, 400, 0.15), "close": (2.0, 400, 0.12), "snap": (2.6, 440, 0.05)}
    FLOOR_TOP = 578                 # the close's lying head's bottom at 608
ZOOM_Y = TWO_FEET + SHOULDER * TWO_TALL  # the shoulder line, which every two-shot/insert zoom holds still
BG_WIDE, BG_SINGLE = 1.06, {"med": 1.25, "close": 1.3, "floor": 1.5}  # background zooms: sharp wides, soft singles
BG_SIDE, PARALLAX = 0.3 * W, 0.3    # a single's background centred on his side of the room; its share of his zoom
SNAP_S, SNAP_AFTER = 4 / FPS, {"walk_in": 0.8, "jump": 0.6, "fall": 0.5}  # a snap's length; it waits for the move
PUSH_RATE, PUSH_MAX, PUSH_AFTER, HOOK_PUSH = 0.035, 1.10, 2.4, 0.10
TILT, MAX_TILTS, SHAKE_PX, SHAKE_S, FALL_LAND = 5, 2, 22, 0.3, 0.5
# J-cut lead; takes' times (the floor take lands with the body), and a wide held longer than SPLIT cuts to his face
LEAD, MIN_CUT, FLOOR_AT, MIN_TAKE, HOOK_MIN, SPLIT = 0.25, 0.6, FALL_LAND, 0.5, 1.7, 3.0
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
# A Short cut from an episode (episode_shorts.py, its skit's "episode_label") closes on a card over its last END_S s:
# the label, then this ask. skit_motion draws it; with plain captions it is the caption.
END_S, END_ASK = 2.0, "Subscribe for every episode"
# An episode's end screen (episode_motion, its last 15 s) holds the frame's left third: from its start (plain.json's
# "end_at") the cast is drawn END_FIT the size toward the frame's right edge, about the feet line, so whatever stood
# in frame stands in its right two-thirds; the background stays as it was.
END_FIT = 2 / 3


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


def screen_side(sides: dict[str, int], who: str, partner: str | None) -> int:
    """who's side of the frame talking with partner: his home side, unless they share it and he came later."""
    s, order = sides[who], list(sides)
    return -s if partner and sides.get(partner) == s and order.index(who) > order.index(partner) else s


def shot_plan(skit: dict, shown: frozenset = frozenset()) -> list[dict]:
    """Per line, by code alone: an insert of the prop it shows when that prop has an image (named in shown); a two-shot
    for whole-body actions, a point at someone the line talks to or the reveal; else a close-up for a face beat, a
    medium for the rest, varied so a cut never jumps on one face, with a wide to establish and after three singles. Then
    its move (snap, push, the hook's push-in), Dutch tilt and shakes."""
    lines, here, sides, plan, tilts = skit["lines"], present(skit), home_sides(skit), [], 0
    for n, ln in enumerate(lines):
        who, do, face, reveal = ln["who"], ln["do"], ln["face"], ln.get("reveal", False)
        prev = plan[-1] if plan else None
        partner = next((l["who"] for l in lines[:n][::-1] + lines[n + 1:] if l["who"] != who
                        and l["who"] in here[n] and l.get("where") == ln.get("where")), None)
        prop = ln.get("show", "")
        # a point at someone the line talks to; at a thing it names, it aims off into the room, never at a roommate
        wide = partner if do != "point" or partner and re.search(
            rf"\b(?:you(?:r|rs|rself|'re)?|{re.escape(partner)})\b", ln.get("say", ""), re.IGNORECASE) else None
        if prop in shown and (reveal or not prev or prev["prop"] != prop):
            kind = "insert"
        elif do in MOVING or do in ("pull", "push") or (partner and reveal) or (do == "point" and wide):
            kind = "two"
        elif reveal:
            kind = "close" if do in SNAP_OK else "med"
        else:
            kind = "close" if do in CLOSE_OK and (do in FACE_BEATS or face != "neutral") else "med"
            if wide and n and (n == 1 or ln.get("where") != lines[n - 1].get("where")):
                kind = "two"                                                     # establishing
            elif prev and prev["who"] == who and prev["kind"] == "insert":
                kind = "close" if do in CLOSE_OK else "med"                      # the prop, then his face
            elif prev and prev["who"] == who and prev["kind"] == kind:           # jump cut: change size
                kind = "med" if kind == "close" else "close" if do in CLOSE_OK else "two" if wide else "med"
            if wide and kind != "two" and len(plan) >= 3 and all(
                    p["kind"] in ("close", "med") or (p["kind"] == "insert" and not p["with"]) for p in plan[-3:]):
                kind = "two"                                                     # a wide after three singles
            if n and lines[n - 1].get("reveal") and prev["reactor"] == who:      # not his reaction's face again
                kind = "two" if wide else "med"
        first = lines[0]["who"]  # the victim reacts if he is in the reveal's room, else whoever is
        reactor = ((first if first != who and first in here[n] and any(
            l["who"] == first and l.get("where") == ln.get("where") for l in lines) else partner) if reveal else None)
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
        plan.append({"kind": kind, "who": who, "do": do, "side": screen_side(sides, who, partner), "partner": partner,
                     "reactor": reactor,  # the partner stays in an insert, but the hook's victim is alone with it
                     "with": partner if (kind == "two" or kind == "insert" and n) and do not in ("pull", "push")
                     else None,
                     "prop": prop if kind == "insert" else None, "move": move, "snap_at": SNAP_AFTER.get(do, 0.0),
                     "tilt": tilt, "shake": [FALL_LAND] if do == "fall" else [0.0] if ln.get("sfx") in HITS else []})
    return plan


def cuts(skit: dict, plan: list[dict], times: list[tuple[float, float]]) -> list[tuple[float, dict]]:
    """The edit in time order, (start s, shot): each line's shot (a J-cut starts it LEAD early), a fall's floor take as
    he lands, line 1's take on the victim, a long wide's cut to his face, the reveal's reaction on the sting.
    shot["line"] is the line it acts."""
    lines, sides, out = skit["lines"], home_sides(skit), []
    for n, (ln, shot, (a, b)) in enumerate(zip(lines, plan, times)):
        start = a
        if (n and shot["kind"] == "close" and ln["do"] == "none" and ln["who"] != lines[n - 1]["who"]
                and not ln.get("reveal") and not lines[n - 1].get("reveal") and a - LEAD - out[-1][0] >= MIN_CUT):
            start = a - LEAD
        # a J-cut's snap and shakes still land on the voice
        shot = {**shot, "line": n, "dur": b - a, "snap_at": shot["snap_at"] + (a - start),
                "shake": [s + (a - start) for s in shot["shake"]]}
        if not shot["move"] and b - start >= PUSH_AFTER and not (shot["kind"] == "two" and ln["do"] in STILL):
            shot["move"] = "push"
        shot["zmax"] = ({"snap": ZOOM, "push": PUSH_MAX, "hook": 1 + HOOK_PUSH}.get(shot["move"], 1.0)
                        * (INSERT_Z if shot["kind"] == "insert" else 1.0))
        out.append((start, shot))
        single = {**shot, "kind": "close", "with": None, "prop": None, "move": "", "snap_at": 0.0, "tilt": False,
                  "shake": [], "zmax": 1.0}
        if ln["do"] == "fall" and b - a >= FLOOR_AT + MIN_TAKE:  # the landing's shake plays on his face
            shot["shake"] = []
            out.append((a + FLOOR_AT, {**single, "floor": True, "shake": [0.0]}))
        elif n == 0 and shot["kind"] == "insert" and ln["do"] in HOOK_TAKE and b - a >= HOOK_MIN:
            out.append((a + min(max(0.55 * (b - a), 1.0), b - a - 0.6),
                        {**single, "move": "snap" if ln["do"] in SNAP_OK | {"jump"} else "", "tilt": True}))
        elif (shot["kind"] in ("two", "insert") and ln["do"] not in MOVING and not ln.get("reveal")
              and b - start > SPLIT):  # no dead spot: halfway, his face (what his arms do aside, in a close)
            out.append((start + (b - start) / 2, {**single, "kind": "close" if ln["face"] != "neutral" else "med",
                                                  "do": ln["do"] if ln["do"] in CLOSE_OK else "none"}))
        if shot["reactor"]:
            r = shot["reactor"]
            out.append((b, {**single, "who": r, "do": "none", "side": screen_side(sides, r, ln["who"]), "react": True,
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
    """(stage, background) matrices: a two-shot/insert's stage zoomed z (an insert's INSERT_Z more) about the ZOOM_Y
    line with the background on it at BG_WIDE (one transform: feet stay on the floor, hands on the prop); a single's
    frame tilted about the centre, its soft background zoomed about the speaker's side (the centre when tilted, near the
    bottom on a floor take, shake room under it)."""
    m = cairo.Matrix()
    if shot["kind"] in ("two", "insert"):
        z *= INSERT_Z if shot["kind"] == "insert" else 1.0
        m.translate(W / 2 + dx, ZOOM_Y + dy)
        m.scale(z, z)
        m.translate(-W / 2, -ZOOM_Y)
        bz, at = BG_WIDE, (W / 2, H / 2)
    else:
        m.translate(W / 2 + dx, H / 2 + dy)
        m.rotate(math.radians(deg))
        m.translate(-W / 2, -H / 2)
        base = SIZES[shot["kind"]][0]
        zoom, floor = (base + (SIZES["snap"][0] - base) * e) * z, shot.get("floor")
        bz = BG_SINGLE["floor" if floor else shot["kind"]] * (1 + PARALLAX * (zoom / base - 1))
        at = (W / 2 if deg else W / 2 + shot["side"] * BG_SIDE, H - 2 * SHAKE_PX if floor else 0.45 * H)
    b = cairo.Matrix(*m)
    b.translate(*at)
    b.scale(bz, bz)
    b.translate(-at[0], -at[1])
    return m, b


def place(shot: dict, e: float, z: float) -> tuple[float, float, float, int]:
    """A single's speaker: (x, feet y, height, facing), his head at the size's spot; lying on a floor take."""
    zoom, hy, look = (u + (v - u) * e for u, v in zip(SIZES[shot["kind"]], SIZES["snap"]))
    tall, facing = TWO_TALL * zoom * z, -shot["side"]
    look = min(look, SHAKE_LOOK) if shot.get("do") == "shake" else look  # room for the tremble marks either side
    if shot.get("floor"):
        hx = W / 2 - facing * FLOOR_X * W
        return hx + facing * HEAD * tall, hy + R * tall, tall, facing
    return W / 2 - facing * look * W, hy + HEAD * tall, tall, facing


@functools.cache
def reach(who: stickman.Character, action: str) -> tuple[float, float, float, float]:
    """How far `who` reaches in front of and behind his feet doing `action`, then above and below them, in heights, the
    most over two seconds of it: measured by drawing him, so whatever stickman.py draws (a push's arms, a pull's lean,
    a jump, a beanie's pom-pom) is framed right."""
    s = cairo.ImageSurface(cairo.FORMAT_A8, 400, 240)
    ctx = cairo.Context(s)
    for k in range(24):
        stickman.draw_character(ctx, who, Pose("shocked", action, k / 12, 2), 200, 220, 100)
    s.flush()
    a = np.frombuffer(s.get_data(), np.uint8).reshape(240, s.get_stride())[:, :400]
    ink, rows = np.flatnonzero(a.any(axis=0)), np.flatnonzero(a.any(axis=1))
    return (ink[-1] + 1 - 200) / 100, (200 - ink[0]) / 100, (220 - rows[0]) / 100, (rows[-1] + 1 - 220) / 100


def _blocking(shot: dict, do: str, side: int, lt: float, seconds: float, me, you=None):
    """A whole-body shot's (speaker's x, his facing, partner's x, feet y, height), a two-shot's or an insert's alike.
    Each stands on his side facing the centre, where the partner or the prop is; by what each reaches, both stay in
    frame through the shot's most zoom (zmax: an insert's cut-in, a snap, a push) and apart; whoever doesn't fit is drawn
    smaller, further back: his shoulders stay on the ZOOM_Y line, so his arms and face stay clear of the caption."""
    z = shot.get("zmax", 1.0)
    half = (W / 2 - MARGIN) / z
    (f, b, up, down), (pf, pb, pu, pd) = (reach(me, "none" if do == "fall" else do),
                                          reach(you, "none") if you else (0.0,) * 4)
    if do == "fall":  # from the middle, his raised hands on whatever stopped him, he falls backward, a whole height
        # long lying down: his feet slide to end centred on the floor, the partner clear of them
        tall = min(FALL_TALL, 2 * half / 1.1)
        x = W / 2 - side * tall / 2 * min(lt / 0.5, 1) ** 2
        return x, -side, W / 2 - side * min(0.38 * W, half - pb * tall), TWO_FEET, tall
    # top to bottom too, zoomed about the shoulder line: only 16:9's short frame ever needs it
    tall = min(TWO_TALL, (2 * half - CLEAR) / (f + b + pf + pb), (ZOOM_Y - MARGIN) / (z * (max(up, pu) + SHOULDER)),
               (H - MARGIN - ZOOM_Y) / (z * (max(down, pd) - SHOULDER)))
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
    elif do == "sneak":  # creeps in on the partner (or the prop) from further out, onto his mark
        x += side * (1 - min(lt / max(seconds, 0.1), 1)) * min(0.08 * W, max(half - b * tall - d_me, 0.0))
    return x, face, W / 2 - side * d_you, ZOOM_Y - SHOULDER * tall, tall


def caption_font(ctx, size: float) -> None:
    ctx.select_font_face(CAPTION_FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(size)


def printable(text: str) -> str:
    """text without what the caption fonts can't draw (emoji), its spaces evened."""
    return " ".join("".join(c for c in text if ord(c) < 0x2000 or c in "’‘“”—–…").split())


def caption_layout(ctx, text: str, size: float, max_px: float = 1000) -> tuple[list[str], float]:
    """The caption's lines and font size: words wrapped inside max_px, the size cut until 3 lines hold it all.
    Characters the caption font can't draw (emoji) are dropped."""
    text = printable(text)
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


def _drawn(folder: Path, style: str, prompts: dict[str, str],
           size: tuple[int, int] = (pipeline.IMAGE_W, pipeline.IMAGE_H)) -> dict[str, Path]:
    """One AI image per name, folder/<name>.png, drawn once at size (pipeline.draw: this PC or Cloudflare, as the
    Settings switch says); episodes draw theirs at pipeline.WIDE."""
    out = {}
    for name, prompt in prompts.items():
        path = folder / f"{pipeline.slugify(name)}.png"
        if not path.exists():
            folder.mkdir(parents=True, exist_ok=True)
            path.write_bytes(pipeline.draw(f"{style} {prompt}", None, size))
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
            # made under a name of its own, then moved into place whole: another render reading the season's copy
            # (an episode's, its Shorts') never meets half of one
            tmp = png.with_name(f"{png.stem}.{os.getpid()}-{random.getrandbits(32):08x}.png")
            try:
                subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(path), "-vf",
                                f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
                                + (",gblur=sigma=8" if soft else ""), str(tmp)], check=True)
                try:
                    os.replace(tmp, png)
                except PermissionError:  # another render has its copy open (Windows): the same bytes, kept
                    if not png.exists():
                        raise
            finally:
                tmp.unlink(missing_ok=True)
        ctx.set_source_surface(cairo.ImageSurface.create_from_png(str(png)), 0, 0)
        ctx.paint()
    return s


def _floor_rgb(cover: cairo.ImageSurface) -> tuple[float, float, float]:
    """The floor's colour: the median of the picture's bottom 5% (carpet between a chair's legs, not the legs)."""
    px = np.frombuffer(cover.get_data(), np.uint8).reshape(H, cover.get_stride())[-H // 20:, :W * 4].reshape(-1, 4)
    b, g, r = np.median(px[:, :3], axis=0) / 255
    return r, g, b


def capitalized(text: str, cast) -> str:
    """text with each cast name spelled as the cast spells it: "mia pranks you" is "Mia pranks you"."""
    for name in cast:
        text = re.sub(rf"\b{re.escape(name)}\b", lambda _: name, text, flags=re.IGNORECASE)
    return text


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
            times: list[tuple[float, float]], mouths: list[list[int]], captions: bool = True,
            end_at: float | None = None):
    """Yields each frame's BGRx bytes: the edit's shot through its camera, under the caption of the line heard (an
    episode Short's closing card over its last END_S s). end_at: an episode's end-screen start (s), from which the
    cast stands in the frame's right two-thirds (END_FIT); None, as for every Short, changes nothing."""
    lines, label = skit["lines"], skit.get("episode_label", "")
    edit = cuts(skit, shot_plan(skit, frozenset(prop_images)), times)
    starts = [s0 for s0, _ in edit]
    total = times[-1][1]
    covers, floors = {}, {}
    says = [capitalized(ln["say"], cast) for ln in lines]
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
        mouth = (mouths[m][k] if m == n and t <= b and k < len(mouths[m]) and not shot.get("react")
                 and not ln.get("narrated") else 0)  # narrated: the narrator speaks it, the hero only acts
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
        if shot.get("floor"):  # floor under the fallen face, whatever furniture stands at the picture's bottom
            if path not in floors:
                floors[path] = _floor_rgb(covers[path, single])
            ctx.rectangle(-SHAKE_PX, FLOOR_TOP, W + 2 * SHAKE_PX, H - FLOOR_TOP + SHAKE_PX)
            g = cairo.LinearGradient(0, FLOOR_TOP, 0, FLOOR_TOP + FLOOR_FADE)
            g.add_color_stop_rgba(0, *floors[path], 0)
            g.add_color_stop_rgba(1, *floors[path], 1)
            ctx.set_source(g)
            ctx.fill()
        if end_at is not None and t >= end_at:  # the end screen's left third kept clear of every face
            ctx.set_matrix(stage.multiply(cairo.Matrix(END_FIT, 0, 0, END_FIT, W * (1 - END_FIT),
                                                       TWO_FEET * (1 - END_FIT))))
        if single:  # looking across the room, from his side of the frame
            x, feet, tall, facing = place(shot, e, z)
            pose = (Pose(shot["face"], "none", st, 0, blink(who), facing) if shot.get("react") else
                    Pose(ln["face"], shot["do"], lt, mouth, blink(who), facing))
            draw_character(ctx, cast[who][0], pose, x, feet, tall)
        else:
            partner = shot["with"]
            x_me, face, x_you, feet, tall = _blocking(shot, ln["do"], side, lt, b - a, cast[who][0],
                                                      cast[partner][0] if partner else None)
            if partner:  # he faces the speaker from the other side
                draw_character(ctx, cast[partner][0], Pose(last_face.get(partner, "neutral"), "none", lt, 0,
                                                            blink(partner), side), x_you, feet, tall)
            arrive = SNAP_AFTER["walk_in"]  # in: he stops walking, on a stride he ends with his feet together
            do = "none" if ln["do"] == "walk_in" and lt >= arrive else ln["do"]
            draw_character(ctx, cast[who][0], Pose(ln["face"], do, lt / arrive if do == "walk_in" else lt, mouth,
                                                    blink(who), face), x_me, feet, tall)
        ctx.identity_matrix()
        if captions and label and t >= total - END_S:
            _caption(ctx, f"{label} — {END_ASK}", CAPTION_SIZE, (1.0, 1.0, 1.0))
        elif captions:
            _caption(ctx, says[n], REVEAL_SIZE if lines[n].get("reveal") else CAPTION_SIZE,
                     cast[lines[n]["who"]][0].color)
        s.flush()
        yield bytes(s.get_data())


def track(seed: str, k: int = 0, mood: str = "comedy") -> Path | None:
    """The mood's track in the bgm folder (comedy's when it has none, as for a mood it doesn't know), the seed's (k: the
    k-th after it); None when there is none. An episode's mood is Gemini's: only a plain word picks."""
    folder = pipeline.bgm_folder()
    tracks = (sorted(folder.glob(f"{mood}_*.mp3")) if mood.isalpha() else []) or sorted(folder.glob("comedy_*.mp3"))
    return tracks[(zlib.crc32(seed.encode()) + k) % len(tracks)] if tracks else None


def _music(seconds: float, seed: str, k: int = 0, mood: str = "comedy") -> np.ndarray:
    """track's music, looped to the length; silence when there is none."""
    n = int(seconds * RATE)
    if not (path := track(seed, k, mood)):
        return np.zeros(n, np.float32)
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(RATE),
                          "-"], capture_output=True, check=True).stdout
    x = np.frombuffer(raw, np.float32)
    return np.tile(x, n // max(len(x), 1) + 1)[:n] if len(x) else np.zeros(n, np.float32)


CROSSFADE = 1.0  # s: at an episode's chapter the next track fades in as the last one fades out


def _bed(total: float, seed: str, chapters: list[float], moods: list[str]) -> np.ndarray:
    """The music, total s long: one comedy track; given chapter start times, a different track at each, of that
    chapter's mood (moods, in step with them; comedy where there is none), crossfaded into the next."""
    marks = {max(c, 0.0): m for c, m in sorted(zip(chapters, moods + ["comedy"] * len(chapters))) if c < total}
    if not marks:
        return _music(total, seed)
    starts = [0.0, *list(marks)[1:]]  # the first chapter's music from the start
    out = np.zeros(int(total * RATE), np.float32)
    for k, (a, b, mood) in enumerate(zip(starts, starts[1:] + [total], marks.values())):
        i = int(a * RATE)
        x = _music(min(b + CROSSFADE, total) - a, seed, k, mood)[:len(out) - i]
        ramp = np.linspace(0, 1, min(int(CROSSFADE * RATE), len(x)), dtype=np.float32)
        if k:
            x[:len(ramp)] *= ramp
        if b < total:  # into the next chapter's
            x[len(x) - len(ramp):] *= ramp[::-1]
        out[i:i + len(x)] += x
    return out


def _mix(skit: dict, wavs: list[Path], times: list[tuple[float, float]], seed: str,
         chapters: list[float] | None = None, moods: list[str] | None = None) -> np.ndarray:
    """Voices at their lines' starts, each line's sound effect (line 1 always has one; a fall's bonk or crash as he
    lands), a sting on the reveal's freeze, and the music under it all, hard-cut at the end so the Short loops back to
    the opening. An episode's music changes track at each of its chapters' start times, to that chapter's mood (moods,
    in step with chapters; comedy without); a Short cut from one plays its chapter's mood (the skit's "mood")."""
    total = times[-1][1]
    if not chapters and skit.get("mood"):  # one chapter; any other skit has no mood: one comedy track, as always
        chapters, moods = [0.0], [skit["mood"]]
    out = BGM_VOLUME * _bed(total, seed, chapters or [], moods or [])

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
                images: dict[str, Path] | None = None, prop_images: dict[str, Path] | None = None,
                cancelled=None) -> Path:
    """job/video.mp4 from the skit and one wav per line. images: location -> background, prop_images: prop -> insert
    (each drawn when None). With HyperFrames set up (motion.py) and MOTION not "off", the captions are motion graphics
    (skit_motion.py) over a caption-free picture; if that fails, the plain captions."""
    say = say or (lambda text: None)
    images = backgrounds(job, skit) if images is None else images
    prop_images = props(job, skit) if prop_images is None else prop_images
    reveal = next((n for n, ln in enumerate(skit["lines"]) if ln.get("reveal")), None)
    times = spans([line_seconds(w) for w in wavs], freeze_after=reveal)
    video = job / "video.mp4"
    if motion.ready() and os.environ.get("MOTION", "on") != "off":
        import skit_motion
        plain, folder = job / "plain.mp4", job / "motion"
        try:
            _encode(job, skit, cast, wavs, times, images, prop_images, say, plain, captions=False)
            say("Adding the motion graphics…")
            sting = times[reveal][1] if reveal is not None else None  # _mix's sting, at the reveal line's end
            motion.project(folder, skit_motion.page(skit, cast, wavs, times, sting, skit.get("episode_label", "")), plain)
            motion.render(folder, video, FPS, cancelled)
            return video
        except pipeline.Cancelled:
            raise
        except Exception as e:
            say(f"Motion graphics failed, plain captions instead: {(str(e) or type(e).__name__)[:200]}")
        finally:
            plain.unlink(missing_ok=True)
            shutil.rmtree(folder, ignore_errors=True)
    return _encode(job, skit, cast, wavs, times, images, prop_images, say, video)


def _encode(job: Path, skit: dict, cast: dict, wavs: list[Path], times: list[tuple[float, float]],
            images: dict[str, Path], prop_images: dict[str, Path], say, video: Path, captions: bool = True,
            chapters: list[float] | None = None, moods: list[str] | None = None, end_at: float | None = None) -> Path:
    """video: the skit's frames (with or without captions) over its mix (chapters and their moods: an episode's),
    leveled. end_at: an episode's end-screen start (_frames)."""
    mix, raw = job / "mix.wav", job / "raw.mp4"
    scipy.io.wavfile.write(mix, RATE, (_mix(skit, wavs, times, job.name, chapters, moods) * 32767).astype(np.int16))
    say("Drawing the frames…")
    ff = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr0", "-s", f"{W}x{H}",
                           "-r", str(FPS), "-i", "-", "-i", str(mix), "-c:v", "libx264", "-preset", "veryfast",
                           "-crf", "20", "-pix_fmt", "yuv420p", "-af", COMPRESS, "-c:a", "aac", "-b:a", "192k",
                           "-shortest", str(raw)],
                          stdin=subprocess.PIPE)
    try:
        for frame in _frames(skit, cast, images, prop_images, times, [mouth_track(w) for w in wavs], captions,
                             end_at):
            ff.stdin.write(frame)
    finally:
        ff.stdin.close()
        ff.wait()
    if ff.returncode != 0:
        raise RuntimeError("ffmpeg failed encoding the skit")
    say("Leveling the sound…")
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
    ap.add_argument("--scene", type=Path, help="a skit JSON file")
    ap.add_argument("--voices", type=Path, help="a folder of ready-made line wavs, 01.wav, 02.wav, ...")
    ap.add_argument("--out", type=Path, help="the folder for video.mp4 and thumbnail.jpg")
    ap.add_argument("--plain", type=Path, help="an episode job: its plain.json drawn into plain.mp4 with no captions")
    args = ap.parse_args(argv)
    if args.plain:  # episode_video.py's, in a landscape child: {cast, skit, wavs, times, images, props, chapters,
        # moods, end_at}, moods one per chapter (comedy without), end_at the end screen's start
        import series
        job = args.plain
        ep = json.loads((job / "plain.json").read_text(encoding="utf-8"))
        files = lambda names: {k: job / v for k, v in names.items()}  # paths absolute or in the job
        print(_encode(job, ep["skit"], series.cast(ep["cast"]), [job / w for w in ep["wavs"]], ep["times"],
                      files(ep["images"]), files(ep["props"]), print, job / "plain.mp4", False, ep["chapters"],
                      ep.get("moods"), ep.get("end_at")))
        return 0
    if not (args.scene and args.out):
        ap.error("--scene and --out are required, or --plain")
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
