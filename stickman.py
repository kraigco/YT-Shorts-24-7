"""Round-head stickmen for the Roommate Wars skits, drawn in code so each character looks the same in every frame.
The look follows Day One Films' "DISCIPLINE": a round pale head with a thick dark outline and black stick limbs.
`python stickman.py [out.png]` saves a contact sheet of every face x every action (default out/stickman-sheet.png)."""
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import cairo

FACES = ("neutral", "angry", "shocked", "laughing", "smug", "scared")
ACTIONS = ("none", "walk_in", "walk_out", "point", "facepalm", "shrug", "hands_up", "jump", "fall", "shake",
           "laugh", "think", "cross_arms", "sneak", "pull", "push", "wave")
ACCESSORIES = ("cap", "glasses", "ponytail", "mustache", "beanie")


@dataclass(frozen=True)
class Character:
    name: str
    accessory: str  # one of ACCESSORIES; anything else draws no accessory
    color: tuple[float, float, float]  # 0-1 RGB: accessory and caption color
    holds: str = ""  # "lantern" hangs a lit lantern from the back hand; anything else holds nothing


@dataclass(frozen=True)
class Pose:
    face: str = "neutral"
    action: str = "none"
    t: float = 0.0  # seconds into the action: walk cycle, jump arc, fall
    mouth: int = 0  # 0 closed, 1 half, 2 open
    blink: bool = False
    facing: int = 1  # 1 faces right, -1 faces left


INK = (0.1, 0.1, 0.12)
SKIN = (0xF2 / 255, 0xEF / 255, 0xE6 / 255)
WHITE = (1.0, 1.0, 1.0)
SWEAT = (0.55, 0.8, 0.95)
# Body sizes are shares of the height, y down from the feet; head features are in head radii, facing right.
LW, R = 0.045, 0.155  # limb width, head radius
HEAD_Y, SHOULDER, HIP, ARM, LEG = R - 1, -0.62, -0.36, 0.16, 0.18
FX, EYE_Y, MOUTH_Y = 0.15, 0.0, 0.48  # features shift toward the facing side
OUTLINE = 0.12  # head outline: 6% of the head's diameter
WAVE = 115  # the waving upper arm's angle


def _limb(ctx, x, y, a1, a2, length):
    """Two segments from (x, y); angles in degrees from straight down, positive toward the facing side."""
    ctx.move_to(x, y)
    for a in (a1, a2):
        x, y = x + length * math.sin(math.radians(a)), y + length * math.cos(math.radians(a))
        ctx.line_to(x, y)
    ctx.stroke()
    return x, y


def _oval(ctx, x, y, rx, ry, a0=0.0, a1=2 * math.pi):
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(rx, ry)
    ctx.arc(0, 0, 1, a0, a1)
    ctx.restore()


def _line(ctx, width, *pts):
    ctx.move_to(*pts[0])
    for p in pts[1:]:
        ctx.line_to(*p)
    ctx.set_line_width(width)
    ctx.stroke()


def _fill_stroke(ctx, color, width):
    ctx.set_source_rgb(*color)
    ctx.fill_preserve()
    ctx.set_source_rgb(*INK)
    ctx.set_line_width(width)
    ctx.stroke()


def _reach(x, y, tx, ty, length):
    """(upper, lower) angles that end a two-segment limb from (x, y) at (tx, ty), the joint bent toward the facing side."""
    a = math.degrees(math.atan2(tx - x, ty - y))
    b = math.degrees(math.acos(min(math.hypot(tx - x, ty - y) / (2 * length), 1)))
    return a + b, a - b


def _tilt(action, t):
    """(lean, drop): degrees the body tips around the feet, positive toward the facing side, and how far it sinks."""
    if action == "laugh":  # doubled over, bobbing four times a second
        return 13 + 2 * math.sin(8 * math.pi * t), 0
    if action == "pull":  # leaning back, tugging twice a second
        return -20 + 3 * math.sin(4 * math.pi * t), 0
    if action == "push":
        return 20, 0
    if action == "sneak":  # hunched and crouched 8% lower
        return 12, 0.08
    return 0, 0


def _angles(action, t):
    """(front arm, back arm), (front leg, back leg), each (upper, lower) angle."""
    arms, legs, feet = ((22, 14), (-22, -14)), ((8, 8), (-8, -8)), None
    if action in ("walk_in", "walk_out"):  # one stride per leg a second = 2 steps a second
        s = 28 * math.sin(2 * math.pi * t)
        legs = ((s, s + min(0, s) * 1.1), (-s, -s - max(0, s) * 1.1))  # the leg behind bends at the knee
        arms = ((-0.8 * s, -0.8 * s + 15), (0.8 * s, 0.8 * s + 15))
    elif action == "point":
        arms = ((88, 92), arms[1])
    elif action == "facepalm":
        arms = ((133, 205), arms[1])  # the hand reaches the brows
    elif action == "shrug":
        arms = ((50, 120), (-50, -120))
    elif action in ("hands_up", "fall"):
        arms = ((110, 160), (-110, -160))
    elif action == "jump" and 0 < t < 0.6:
        arms, legs = ((120, 145), (-120, -145)), ((50, -10), (-20, -70))
    elif action == "shake":
        arms, legs = ((35, 150), (-35, -150)), ((14, 14), (-14, -14))
    elif action == "laugh":  # holding the belly
        arms, feet = ((67, -42), (54, -38)), ((0.15, 0), (0.03, 0))
    elif action == "think":  # a hand at the chin, the other arm across the waist under that elbow
        arms = ((68, 210), (-20, 85))
    elif action == "cross_arms":  # forearms folded across the chest
        arms = ((50, -100), (-50, 100))
    elif action == "sneak":  # paws up, a knee raised high once a second, each foot in turn
        k = math.cos(math.pi * t)
        arms = ((110, 20), (95, 10))
        feet = tuple((x + (0.22 - x) * p, -0.1 * p) for x, p in ((0.16, max(k, 0)), (0, max(-k, 0))))
    elif action == "pull":  # arms straight out at shoulder height, the front leg braced
        arms, feet = ((70, 70), (62, 62)), ((0, 0), (-0.17, 0))
    elif action == "push":  # the back leg in line with the body
        arms, feet = ((110, 110), (100, 100)), ((0.2, 0), (0, 0))
    elif action == "wave":  # the forearm swings three times a second, the hand always clear of the head
        arms = ((WAVE, 125 + 25 * math.sin(6 * math.pi * t)), arms[1])
    if action == "fall":
        legs = ((35, 35), legs[1])
    if feet:  # the feet stay planted however the body tips
        lean, drop = _tilt(action, t)
        r = math.radians(lean)
        hip = (-HIP * math.sin(r), HIP * math.cos(r) + drop)
        legs = tuple(tuple(a + lean for a in _reach(*hip, *f, LEG)) for f in feet)
    return arms, legs


def _face(ctx, face, mouth, blink):
    m = min(max(mouth, 0), 2)
    ctx.set_source_rgb(*INK)
    for s in (-1, 1):  # back eye, front eye
        ex = FX + 0.33 * s
        inner, outer = ex - 0.16 * s, ex + 0.16 * s
        # brows
        if face in ("shocked", "laughing") or (face == "smug" and s < 0):
            ctx.new_sub_path()
            ctx.arc(ex, {"shocked": -0.3, "laughing": -0.24}.get(face, -0.36), 0.16, math.radians(205), math.radians(335))
            ctx.set_line_width(0.09)
            ctx.stroke()
        else:
            iy, oy = {"angry": (-0.2, -0.44), "scared": (-0.46, -0.28), "smug": (-0.25, -0.3)}.get(face, (-0.33, -0.33))
            _line(ctx, 0.12 if face == "angry" else 0.09, (inner, iy), (outer, oy))
        # eyes
        if face == "laughing":
            ctx.new_sub_path()
            ctx.arc(ex, EYE_Y + 0.1, 0.13, math.radians(200), math.radians(340))
            ctx.set_line_width(0.09)
            ctx.stroke()
        elif blink:
            _line(ctx, 0.07, (ex - 0.12, EYE_Y), (ex + 0.12, EYE_Y))
        elif face in ("shocked", "scared"):
            big = 0.2 if face == "shocked" else 0.17
            ctx.new_sub_path()
            ctx.arc(ex, EYE_Y, big, 0, 2 * math.pi)
            _fill_stroke(ctx, WHITE, 0.06)
            _oval(ctx, ex + 0.03, EYE_Y, 0.06, 0.06)
            ctx.fill()
        elif face == "smug":  # half-lidded, looking sideways
            _oval(ctx, ex, EYE_Y, 0.12, 0.14, 0, math.pi)
            ctx.close_path()
            ctx.fill()
            _line(ctx, 0.06, (ex - 0.16, EYE_Y), (ex + 0.16, EYE_Y))
        else:
            _oval(ctx, ex, EYE_Y, 0.11 if face == "angry" else 0.1, 0.11 if face == "angry" else 0.15)
            ctx.fill()
    # mouth
    x, y = FX, MOUTH_Y
    if face == "angry":
        if m == 0:
            ctx.new_sub_path()
            ctx.arc(x, y + 0.2, 0.22, math.radians(220), math.radians(320))
            ctx.set_line_width(0.08)
            ctx.stroke()
        else:  # a shouting frown, flat at the bottom
            h = (0.14, 0.26)[m - 1]
            _oval(ctx, x, y + h / 2, 0.26, h, math.pi, 2 * math.pi)
            ctx.close_path()
            ctx.fill()
    elif face == "shocked":
        if m == 0:
            ctx.new_sub_path()
            ctx.arc(x, y, 0.08, 0, 2 * math.pi)
            ctx.set_line_width(0.07)
            ctx.stroke()
        else:
            _oval(ctx, x, y + 0.02, (0.12, 0.16)[m - 1], (0.17, 0.26)[m - 1])
            ctx.fill()
    elif face == "laughing":  # a D-shaped grin that opens wider
        _oval(ctx, x, y - 0.1, 0.3, (0.14, 0.26, 0.38)[m], 0, math.pi)
        ctx.close_path()
        ctx.fill()
    elif face == "smug":  # a lopsided smirk, up on the facing side
        ctx.move_to(x - 0.2, y)
        d = (0.12, 0.22, 0.36)[m]
        ctx.curve_to(x - 0.05, y + d, x + 0.15, y + d * 0.7, x + 0.26, y - 0.12)
        if m == 0:
            ctx.set_line_width(0.08)
            ctx.stroke()
        else:
            ctx.close_path()
            ctx.fill()
    elif face == "scared":
        if m == 0:  # a wobbly line
            _line(ctx, 0.07, *[(x - 0.22 + i * 0.0733, y + (0.04 if i % 2 else -0.04)) for i in range(7)])
        else:  # a grimace with clenched teeth
            _oval(ctx, x, y, 0.24, (0.1, 0.18)[m - 1])
            ctx.fill()
            ctx.set_source_rgb(*WHITE)
            _line(ctx, 0.05, (x - 0.17, y), (x + 0.17, y))
        ctx.move_to(-0.72, -0.59)  # a sweat drop on the back of the forehead
        ctx.curve_to(-0.7, -0.47, -0.62, -0.41, -0.62, -0.35)
        ctx.arc(-0.72, -0.35, 0.1, 0, math.pi)
        ctx.curve_to(-0.82, -0.41, -0.74, -0.47, -0.72, -0.59)
        _fill_stroke(ctx, SWEAT, 0.04)
    else:  # neutral
        if m == 0:
            _line(ctx, 0.08, (x - 0.18, y), (x + 0.18, y))
        else:
            _oval(ctx, x, y, (0.16, 0.2)[m - 1], (0.09, 0.2)[m - 1])
            ctx.fill()


def _head(ctx, who, face, pose):
    ctx.save()
    ctx.translate(0, HEAD_Y)
    ctx.scale(R, R)
    acc, color = who.accessory, who.color
    if acc == "ponytail":  # the tail hangs behind the head
        ctx.save()
        ctx.translate(-1.12, 0.05)
        ctx.rotate(0.4)
        ctx.scale(0.28, 0.55)
        ctx.arc(0, 0, 1, 0, 2 * math.pi)
        ctx.restore()
        _fill_stroke(ctx, color, 0.08)
    ctx.arc(0, 0, 1, 0, 2 * math.pi)
    _fill_stroke(ctx, SKIN, OUTLINE)
    if acc == "beanie":  # a knit dome, a folded cuff above the brows and a pom-pom
        ctx.arc(0, 0, 1.12, math.pi + 0.567, 2 * math.pi - 0.567)
        ctx.close_path()
        _fill_stroke(ctx, color, 0.08)
        ctx.rectangle(-0.9, -0.68, 1.8, 0.2)
        _fill_stroke(ctx, tuple(c * 0.75 for c in color), 0.08)
        ctx.arc(0, -1.15, 0.2, 0, 2 * math.pi)
        _fill_stroke(ctx, color, 0.08)
    if acc in ("cap", "ponytail"):
        top = math.asin(0.55 / 1.05)
        ctx.arc(0, 0, 1.05, math.pi - 0.2 if acc == "ponytail" else math.pi + top, 2 * math.pi - top)
        if acc == "ponytail":  # a fringe swept to the back
            ctx.curve_to(0.3, -0.42, -0.55, -0.5, -0.75, 0.15)
        ctx.close_path()
        _fill_stroke(ctx, color, 0.08)
        if acc == "cap":  # the brim, toward the facing side
            ctx.rectangle(0.35, -0.62, 1.0, 0.18)
            _fill_stroke(ctx, color, 0.08)
        else:  # the hair tie
            ctx.arc(-0.9, -0.45, 0.1, 0, 2 * math.pi)
            ctx.set_source_rgb(*INK)
            ctx.fill()
    _face(ctx, face, pose.mouth, pose.blink)
    if acc == "glasses":
        for width, c in ((0.17, INK), (0.09, color)):
            ctx.set_source_rgb(*c)
            for s in (-1, 1):
                ctx.new_sub_path()
                ctx.arc(FX + 0.33 * s, EYE_Y, 0.24, 0, 2 * math.pi)
            ctx.move_to(FX - 0.09, EYE_Y - 0.03)
            ctx.line_to(FX + 0.09, EYE_Y - 0.03)
            ctx.move_to(FX - 0.57, EYE_Y)
            ctx.line_to(-0.97, EYE_Y - 0.1)
            ctx.set_line_width(width)
            ctx.stroke()
    elif acc == "mustache":
        for s in (-1, 1):
            ctx.save()
            ctx.translate(FX + 0.16 * s, MOUTH_Y - 0.2)
            ctx.rotate(0.3 * s)
            ctx.scale(0.2, 0.1)
            ctx.arc(0, 0, 1, 0, 2 * math.pi)
            ctx.restore()
            _fill_stroke(ctx, color, 0.06)
    ctx.restore()


def _lantern(ctx, x, y):
    """A small lit lantern hanging from the hand at (x, y): a short handle, a dark frame, a warm glowing body."""
    ctx.set_line_width(0.012)
    ctx.new_path()
    ctx.arc(x, y + 0.012, 0.02, math.pi, 2 * math.pi)  # the handle
    ctx.stroke()
    ctx.rectangle(x - 0.03, y + 0.03, 0.06, 0.085)
    _fill_stroke(ctx, (1.0, 0.72, 0.25), 0.014)
    _line(ctx, 0.01, (x, y + 0.03), (x, y + 0.115))  # the frame's middle bar
    ctx.rectangle(x - 0.038, y + 0.115, 0.076, 0.012)  # the base
    ctx.set_source_rgb(*INK)
    ctx.fill()


def draw_character(ctx: "cairo.Context", who: Character, pose: Pose, x: float, y: float, height: float) -> None:
    """Draws `who` with feet at (x, y) px, `height` px from the top of the head to the feet."""
    face = pose.face if pose.face in FACES else "neutral"
    action = pose.action if pose.action in ACTIONS else "none"
    t = pose.t
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(height * (-1 if pose.facing < 0 else 1), height)
    if action == "shake":  # a jitter of up to 2% of the height
        ctx.translate(0.02 * math.sin(t * 83), 0.02 * math.sin(t * 61 + 1))
    elif action == "jump" and 0 < t < 0.6:  # a 0.6 s arc, 15% of the height at the top
        p = t / 0.6
        ctx.translate(0, -0.6 * p * (1 - p))
    elif action == "fall":  # tips over backward, speeding up, lying down at 0.5 s
        a = math.pi / 2 * min(max(t, 0) / 0.5, 1) ** 2
        ctx.translate(0, -R * math.sin(a))
        ctx.rotate(-a)
    elif action == "push":  # straining
        ctx.translate(0.004 * math.sin(t * 83), 0)
    lean, drop = _tilt(action, t)
    ctx.translate(0, drop)
    ctx.rotate(math.radians(lean))
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.set_source_rgb(*INK)
    ctx.set_line_width(LW)
    arms, legs = _angles(action, t)
    back = None
    for a in legs:
        _limb(ctx, 0, HIP, *a, LEG)
    _line(ctx, LW, (0, HIP), (0, HEAD_Y + R))
    _head(ctx, who, face, pose)
    ctx.set_source_rgb(*INK)
    ctx.set_line_width(LW)
    for a in arms[::-1]:
        hand = _limb(ctx, 0, SHOULDER, *a, ARM)
        back = back or hand  # the first arm drawn is the back one
        if action in ("pull", "push"):  # hands gripping or flat against it
            ctx.arc(*hand, 0.04, 0, 2 * math.pi)
            ctx.fill()
    if who.holds == "lantern":
        _lantern(ctx, *back)
    if action in ("facepalm", "think", "wave"):  # the palm over the face, under the chin, waving
        ctx.arc(*hand, 0.05, 0, 2 * math.pi)
        ctx.fill()
    if action == "shake":  # tremble marks either side of the head
        for s in (0, math.pi):
            for rr in (1.35, 1.6):
                ctx.new_sub_path()
                ctx.arc(0, HEAD_Y, R * rr, s - 0.35, s + 0.35)
        ctx.set_line_width(0.012)
        ctx.stroke()
    if action == "wave":  # swish marks over the swinging hand
        e = math.radians(WAVE)
        for rr in (1.3, 1.55):
            ctx.new_sub_path()
            ctx.arc(ARM * math.sin(e), SHOULDER + ARM * math.cos(e), ARM * rr, math.radians(-60), math.radians(-10))
        ctx.set_line_width(0.012)
        ctx.stroke()
    ctx.restore()


def snapshot(who: Character, pose: Pose, w: int = 400, h: int = 800) -> bytes:
    """One character on a transparent w x h surface, feet at (w/2, h*0.95), height h*0.9; ARGB32 bytes."""
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    draw_character(cairo.Context(s), who, pose, w / 2, h * 0.95, h * 0.9)
    s.flush()
    return bytes(s.get_data())


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "out" / "stickman-sheet.png"
    cast = [Character("Jake", "cap", (0.85, 0.28, 0.23)), Character("Ben", "glasses", (0.23, 0.49, 0.85)),
            Character("Mia", "ponytail", (0.23, 0.7, 0.45)), Character("Mr. Grumble", "mustache", (0.61, 0.35, 0.71)),
            Character("You", "beanie", (0.36, 0.42, 0.5), holds="lantern")]
    cw, ch = 220, 360
    sheet = cairo.ImageSurface(cairo.FORMAT_RGB24, cw * len(ACTIONS), ch * len(FACES))
    ctx = cairo.Context(sheet)
    ctx.set_source_rgb(0.36, 0.4, 0.47)  # the renderer's plain backdrop, #5B6577
    ctx.paint()
    ctx.select_font_face("Arial", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(17)
    for r, face in enumerate(FACES):
        for c, action in enumerate(ACTIONS):
            draw_character(ctx, cast[(r + c) % len(cast)], Pose(face, action, 0.3, mouth=c % 3), c * cw + cw / 2, r * ch + ch - 40, 280)
            ctx.set_source_rgb(1, 1, 1)
            ctx.move_to(c * cw + 8, r * ch + ch - 12)
            ctx.show_text(f"{face} / {action} m{c % 3}")
    out.parent.mkdir(exist_ok=True)
    sheet.write_to_png(str(out))
    print(out)
