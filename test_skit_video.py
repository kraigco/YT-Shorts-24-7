import bisect, contextlib, hashlib, itertools, json, math, os, shutil, subprocess, sys, tempfile
from pathlib import Path

import cairo
import numpy as np
import scipy.io.wavfile

import motion
import pipeline
import skit as sk
import skit_video as sv
from stickman import Pose

HERE = Path(__file__).parent
CAST = sk.load_cast(HERE / "channels" / "skits" / "cast.json")


def wav(path: Path, *parts: tuple[float, float], rate: int = 24000) -> Path:
    """parts: (seconds, amplitude) runs of a 220 Hz tone, 0 amplitude for silence; 16-bit mono like Pocket TTS."""
    x = np.concatenate([a * np.sin(2 * np.pi * 220 * np.arange(int(s * rate)) / rate) for s, a in parts])
    scipy.io.wavfile.write(path, rate, (x * 32767).astype(np.int16))
    return path


def solid_png(path: Path, rgb=(1.0, 0.6, 0.0)) -> Path:
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, 90, 160)
    ctx = cairo.Context(s)
    ctx.set_source_rgb(*rgb)
    ctx.paint()
    s.write_to_png(str(path))
    return path


def rgb_at(video: Path, seconds: float, x: int, y: int) -> np.ndarray:
    """One pixel of the frame at seconds; 0 reads a still image, which a seek leaves empty."""
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", *(["-ss", str(seconds)] if seconds else []), "-i", str(video),
                          "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(1920, 1080, 3)[y, x].astype(int)


def line(who, say, face="neutral", do="none", reveal=False, where="kitchen", sfx=""):
    return {"who": who, "say": say, "face": face, "do": do, "sfx": sfx, "where": where, "reveal": reveal}


def test_spans_start_at_zero_and_keep_gaps():
    got = sv.spans([1.0, 2.0, 0.5])
    want = [(0.0, 1.0), (1.15, 3.15), (3.3, 3.8)]
    assert all(abs(a - b) < 1e-9 for g, w in zip(got, want) for a, b in zip(g, w)), got
    held = sv.spans([1.0, 2.0, 0.5], freeze_after=1)  # the reveal's freeze pushes what follows
    assert abs(held[2][0] - (3.15 + sv.FREEZE + sv.GAP)) < 1e-9, held


def test_short_or_silent_line_lasts_min():
    d = Path(tempfile.mkdtemp())
    quiet = wav(d / "quiet.wav", (0.1, 0.0))
    assert sv.line_seconds(quiet) == sv.MIN_LINE
    assert set(sv.mouth_track(quiet)) <= {0}


def test_mouth_track_opens_on_loud():
    d = Path(tempfile.mkdtemp())
    track = sv.mouth_track(wav(d / "a.wav", (0.5, 0.0), (0.5, 0.5)))
    assert len(track) == 24 and track[:12] == [0] * 12 and track[12:] == [2] * 12, track


def test_every_voice_equally_loud():
    # Pocket's marius peaks near 0.14 while michael nears 0.5: each line is leveled, so no character is drowned out.
    t = np.arange(24000) / 24000
    quiet, loud = sv.level(0.1 * np.sin(2 * np.pi * 220 * t)), sv.level(0.6 * np.sin(2 * np.pi * 220 * t))
    rms = lambda x: float(np.sqrt(np.mean(x ** 2)))
    assert abs(rms(quiet) - rms(loud)) < 0.01 * rms(loud) and np.abs(quiet).max() <= 0.95
    assert not sv.level(np.zeros(100)).any()  # silence stays silent, no division by zero


def test_level_follows_tone():
    x = 0.3 * np.sin(2 * np.pi * 220 * np.arange(24000) / 24000)
    rms = lambda y: float(np.sqrt(np.mean(y ** 2)))
    normal = rms(sv.level(x))
    assert abs(rms(sv.level(x, "shout")) / normal - 10 ** (3 / 20)) < 0.01
    assert abs(rms(sv.level(x, "whisper")) / normal - 10 ** (-6 / 20)) < 0.01
    assert rms(sv.level(x, "sarcastic")) == rms(sv.level(x, "nope")) == normal


def test_mix_uses_each_lines_tone():
    d = Path(tempfile.mkdtemp())
    skit = {"lines": [dict(line("Ben", "a"), tone="normal"), dict(line("Jake", "b"), tone="whisper"),
                      dict(line("Mia", "c"), tone="shout")]}
    wavs = [wav(d / f"{n}.wav", (1.0, 0.4)) for n in range(3)]
    times = sv.spans([1.0] * 3)
    music, sound = sv._music, sv.sfx.sound
    try:
        sv._music = lambda seconds, seed: np.zeros(int(seconds * sv.RATE), np.float32)
        sv.sfx.sound = lambda name: np.zeros(0, np.float32)
        out = sv._mix(skit, wavs, times, "seed")
    finally:
        sv._music, sv.sfx.sound = music, sound
    rms = [float(np.sqrt(np.mean(out[int((a + 0.1) * sv.RATE):int((b - 0.1) * sv.RATE)] ** 2))) for a, b in times]
    assert abs(rms[1] / rms[0] - 10 ** (-6 / 20)) < 0.02 and abs(rms[2] / rms[0] - 10 ** (3 / 20)) < 0.02, rms


def test_shot_plan():
    skit = {"lines": [line("Ben", "Why is it screaming?", "shocked", "shake"), line("Jake", "Whoa!", do="fall"),
                      line("Mia", "It was me.", "smug", reveal=True)]}
    plan = sv.shot_plan(skit)
    assert plan[0]["kind"] == "close" and plan[0]["who"] == "Ben" and plan[0]["tilt"] and plan[0]["move"] == ""
    assert plan[1]["kind"] == "two" and plan[1]["with"] == "Ben"  # a fall needs the whole body and someone to see it
    assert plan[1]["shake"] == [sv.FALL_LAND]  # as he lands
    assert plan[2]["kind"] == "two" and plan[2]["with"] == "Jake" and plan[2]["move"] == "snap"  # the reveal


def test_shot_plan_cuts_to_the_prop_shown():
    skit = {"props": {"wrap": "plastic wrap over a doorway", "stapler": "a stapler in jelly"},
            "lines": [dict(line("Ben", "Who wrapped the door?", "shocked", "point"), show="wrap"),
                      line("Jake", "Not me. You!", do="point"), line("Ben", "Hmm."),
                      dict(line("Mia", "Me. And your stapler.", "smug", reveal=True), show="stapler"),
                      dict(line("Jake", "What's that?"), show="sofa")]}  # a prop not in the skit: no insert
    plan = sv.shot_plan(skit, frozenset({"wrap", "stapler"}))
    assert [p["kind"] for p in plan] == ["insert", "two", "med", "insert", "med"], plan
    assert plan[0]["prop"] == "wrap" and plan[0]["with"] is None and plan[3]["prop"] == "stapler"
    assert plan[3]["with"] == "Ben"  # the hook's victim is alone with it; later inserts keep who is there
    assert plan[0]["move"] == "hook" and plan[3]["move"] == "snap"
    assert plan[1]["with"] == "Ben"  # pointing at him needs him in frame
    # no images yet: Ben points at the door he names, off into the room, not at Jake
    assert [p["kind"] for p in sv.shot_plan(skit)] == ["med", "two", "med", "two", "med"]
    # a point at a thing he names, not at someone he talks to, aims off into the room: never at a roommate
    things = {"lines": [line("Ben", "a"), line("Jake", "The copy machine said hello!", "shocked", "point")]}
    assert sv.shot_plan(things)[1]["kind"] == "med"


def test_home_sides_by_first_line():
    skit = {"lines": [line("Mia", "a"), line("Ben", "b"), line("Mia", "c"), line("Jake", "d"), line("Mr. Grumble", "e")]}
    assert sv.home_sides(skit) == {"Mia": -1, "Ben": 1, "Jake": -1, "Mr. Grumble": 1}


def drawn(skit: dict, prop_images: dict | None = None) -> list[list[tuple]]:
    """Per line, its first frame's characters as (name, facing, x), in drawing order (the speaker last)."""
    calls, frames, orig = [], [], sv.draw_character
    sv.draw_character = lambda ctx, who, pose, x, y, tall: calls.append((who.name, pose.facing, round(x)))
    try:
        times = sv.spans([0.5] * len(skit["lines"]))
        for _ in sv._frames(skit, CAST, {}, prop_images or {}, times, [[0]] * len(times)):
            frames.append(calls[:])
            calls.clear()
    finally:
        sv.draw_character = orig
    return [frames[math.ceil(a * sv.FPS - 1e-6)] for a, _ in times]


def test_close_ups_face_across_from_home_side():
    # Ben speaks first (left, so he looks right), Jake second (right, looking left), whatever the line's number
    skit = {"lines": [line("Ben", "a"), line("Jake", "b"), line("Jake", "c"), line("Ben", "d")]}
    assert [f[-1][:2] for f in drawn(skit)] == [("Ben", 1), ("Jake", -1), ("Jake", -1), ("Ben", 1)]


def test_two_shot_on_home_sides_facing_each_other():
    skit = {"lines": [line("Ben", "a"), line("Jake", "You b", do="point"), line("Mia", "c"), line("Ben", "d"),
                      line("Mia", "You e", do="point")]}
    where = lambda frame: [(name, facing, "left" if x < sv.W / 2 else "right") for name, facing, x in frame]
    frames = drawn(skit)
    assert where(frames[1]) == [("Ben", 1, "left"), ("Jake", -1, "right")], frames[1]  # Jake points across at Ben
    # Mia and Ben both start on the left: Ben, there first, keeps his, the newcomer Mia takes the right
    assert where(frames[4]) == [("Ben", 1, "left"), ("Mia", -1, "right")], frames[4]


def test_insert_keeps_the_pair_on_their_marks():
    # cut in on the prop's picture, the pair stand where the two-shot had them (no one vanishes or jumps); the hook's
    # victim is alone with it
    skit = {"props": {"phone": "a phone", "hole": "a hole"},
            "lines": [dict(line("Ben", "a", "shocked"), show="hole"), dict(line("Jake", "b", do="point"), show="phone"),
                      line("Ben", "c", do="shrug"), line("Jake", "You!", do="point")]}
    d = Path(tempfile.mkdtemp())
    frames = drawn(skit, {"phone": solid_png(d / "phone.png"), "hole": solid_png(d / "hole.png")})
    assert [f[:2] for f in frames[0]] == [("Ben", 1)]
    (ben, bf, bx), (jake, jf, jx) = frames[1]
    assert (ben, bf, jake, jf) == ("Ben", 1, "Jake", -1) and bx < sv.W / 2 < jx  # Jake faces the phone, Ben him
    assert frames[1] == frames[3], frames  # the two-shot's marks, which the insert's camera only cuts in on
    m, _ = sv.view({"kind": "insert"}, 0.0, 1.0, 0.0, 0.0, 0.0)
    assert abs(m.transform_distance(1, 0)[0] - sv.INSERT_Z) < 1e-9 and m.transform_point(0, sv.ZOOM_Y)[1] == sv.ZOOM_Y


def ink(who, pose: Pose, x: float, feet: float, tall: float, m: cairo.Matrix | None = None) -> np.ndarray:
    """Where one figure inks, drawn for real at half size, through the camera's stage matrix m."""
    s = cairo.ImageSurface(cairo.FORMAT_A8, sv.W // 2, sv.H // 2)
    ctx = cairo.Context(s)
    ctx.scale(0.5, 0.5)
    ctx.transform(m or cairo.Matrix())
    sv.stickman.draw_character(ctx, who, pose, x, feet, tall)
    s.flush()
    return np.frombuffer(s.get_data(), np.uint8).reshape(sv.H // 2, s.get_stride())[:, :sv.W // 2] > 0


FRONT = {"point", "wave", "facepalm", "think"}  # the gesture is the front hand's
GESTURES = FRONT | {"shrug", "hands_up", "cross_arms", "pull", "push"}  # both hands'
HAND_Y = 1029  # a gesturing hand stays this far above a 3-line caption (top 1039)


def hands(action: str, lt: float, facing: int, x: float, feet: float, tall: float) -> list[tuple[float, float]]:
    """A figure's gesturing hands, px: the ends of stickman's arms, leaned and dropped as it draws them."""
    arms, _ = sv.stickman._angles(action, lt)
    lean, drop = sv.stickman._tilt(action, lt)
    r, out = math.radians(lean), []
    for up, lo in arms[:1] if action in FRONT else arms:
        hx = sv.stickman.ARM * (math.sin(math.radians(up)) + math.sin(math.radians(lo)))
        hy = sv.SHOULDER + sv.stickman.ARM * (math.cos(math.radians(up)) + math.cos(math.radians(lo)))
        out.append((x + facing * (hx * math.cos(r) - hy * math.sin(r)) * tall,
                    feet + (hx * math.sin(r) + hy * math.cos(r) + drop) * tall))
    return out


def test_walk_in_stops_once_in():
    # she walks in from her edge, then stands: no walking on the spot through the rest of the line
    calls, frames, orig = [], [], sv.draw_character
    sv.draw_character = lambda ctx, who, pose, x, y, tall: calls.append((who.name, pose.action, pose.t))
    try:
        times = sv.spans([1.0, 1.5])
        for _ in sv._frames({"lines": [line("Ben", "a"), line("Mia", "b", do="walk_in")]}, CAST, {}, {}, times,
                            [[0]] * 2):
            frames.append(calls[-1])
            calls.clear()
    finally:
        sv.draw_character = orig
    at = lambda s: frames[round((times[1][0] + s) * sv.FPS)][:2]
    assert at(0.4) == ("Mia", "walk_in") and at(sv.SNAP_AFTER["walk_in"]) == at(1.4) == ("Mia", "none"), frames
    # her last stride ends with her legs together, so standing still doesn't pop them
    last = [t for _, do, t in frames if do == "walk_in"][-1]
    assert abs(math.sin(2 * math.pi * last)) < 0.35, last


def test_whole_body_shots_stay_in_frame_and_apart():
    # every action (a push's arms, a pull's lean, ...), in a two-shot or cut in on an insert: in frame through the
    # reveal's zoom, clear of the partner, the gesturing hands above the caption. Mia's ponytail sticks out behind,
    # Jake's cap in front: the widest pair. A pull or push mimes alone, never at a roommate.
    mia, jake = CAST["Mia"][0], CAST["Jake"][0]
    actions = set(sv.stickman.ACTIONS) | {"pull", "push", "sneak", "laugh", "wave"}
    for action, kind, zoom in itertools.product(sorted(actions - {"walk_in", "walk_out"}), ("two", "insert"),
                                                (False, True)):
        z = sv.ZOOM if zoom else 1.0
        shot = {"kind": kind, "zmax": z * (sv.INSERT_Z if kind == "insert" else 1.0)}  # as cuts() sets it
        m, _ = sv.view(shot, 0.0, z, 0.0, 0.0, 0.0)  # zoomed about ZOOM_Y
        pair = action not in ("pull", "push")
        for lt in (1.0,) if action == "fall" else (0.0, 0.3, 0.6, 1.1):  # a fall: lying down
            x, face, x_you, feet, tall = sv._blocking(shot, action, -1, lt, 2.0, mia, jake if pair else None)
            figures = [ink(mia, Pose("shocked", action, lt, 2, False, face), x, feet, tall, m)]
            if pair:
                figures.append(ink(jake, Pose("neutral", "none", lt, 0, False, -1), x_you, feet, tall, m))  # at her
            cols = [np.flatnonzero(a.any(axis=0)) for a in figures]
            for a, c in zip(figures, cols):
                rows = np.flatnonzero(a.any(axis=1))
                assert 0 < c[0] and c[-1] < sv.W // 2 - 1 and 0 < rows[0] and rows[-1] < sv.H // 2 - 1, (
                    action, kind, zoom, lt, c[[0, -1]], rows[[0, -1]])
            if pair and action != "fall":  # lying down he may reach her feet
                assert cols[0][-1] < cols[1][0], (action, kind, zoom, lt, cols[0][-1], cols[1][0])
            if action in GESTURES:
                y = max(m.transform_point(*h)[1] for h in hands(action, lt, face, x, feet, tall))
                assert y <= HAND_Y, (action, kind, zoom, lt, y)


def test_singles_stay_in_frame_above_the_caption():
    # a medium or close-up of every action it may hold, pushed, tilted and shaking: in frame above the caption, the
    # chin and gesturing hand above a 3-line caption, the chin above the reveal's (983) at a snap's end and in an
    # unpushed close (a shake, never a reveal's close, aside: its tremble may dip 2%)
    cases = ([("med", 0, a) for a in sv.CLOSE_OK | sv.CHEST | {"point"}] + [("close", 0, a) for a in sv.CLOSE_OK]
             + [("close", 1, a) for a in sv.SNAP_OK])
    for (kind, e, action), side, who in itertools.product(cases, (-1, 1), (CAST["Mia"][0], CAST["Jake"][0])):
        shot = {"kind": kind, "side": side, "do": action}
        for z, tilt, sh, lt in itertools.product((1.0,) if e else (1.0, sv.PUSH_MAX), (False, True),
                                                 (0, -sv.SHAKE_PX, sv.SHAKE_PX), (0, .1, .2, .3, .45, .6, .9, 1.3)):
            x, feet, tall, facing = sv.place(shot, e, z)
            deg = sv.TILT * facing if tilt else 0.0
            m, _ = sv.view(shot, e, z, deg, sh, sh)
            a = ink(who, Pose("shocked", action, lt, 2, False, facing), x, feet, tall, m)[:520]  # above y 1040
            cols, rows = np.flatnonzero(a.any(axis=0)), np.flatnonzero(a.any(axis=1))
            assert cols[0] * 2 >= 4 and cols[-1] * 2 + 2 <= sv.W - 4 and rows[0] * 2 >= 4, (
                kind, e, action, side, who.name, z, deg, sh, lt, cols[[0, -1]] * 2, rows[0] * 2)
            if sh:
                continue
            lean, drop = sv.stickman._tilt(action, lt)
            jx, jy = (0.02 * math.sin(lt * 83), 0.02 * math.sin(lt * 61 + 1)) if action == "shake" else (0, 0)
            r = math.radians(lean)
            hx, hy = jx - sv.stickman.HEAD_Y * math.sin(r), jy + sv.stickman.HEAD_Y * math.cos(r) + drop
            chin = m.transform_point(x + facing * hx * tall, feet + hy * tall)[1] + sv.R * tall + sv.SHAKE_PX
            assert chin <= 1039, (kind, e, action, z, deg, lt, chin)
            if (e or (kind == "close" and z == 1.0)) and action != "shake":
                assert chin <= 983, (kind, e, action, deg, lt, chin)
            if action in GESTURES:
                y = max(m.transform_point(*h)[1] for h in hands(action, lt, facing, x, feet, tall))
                assert y <= HAND_Y, (kind, e, action, z, deg, lt, y)


def test_floor_take_face_above_the_caption():
    # the fallen face lies off centre, behind him, whole and above the caption (his arms may reach under it)
    for side in (-1, 1):
        x, feet, tall, facing = sv.place({"kind": "close", "side": side, "floor": True}, 0.0, 1.0)
        m = cairo.Matrix()  # stickman's lying-down transform
        m.translate(x, feet)
        m.scale(tall * facing, tall)
        m.translate(0, -sv.R)
        m.rotate(-math.pi / 2)
        hx, hy = m.transform_point(0, sv.stickman.HEAD_Y)
        assert abs(hx - (sv.W / 2 - facing * sv.FLOOR_X * sv.W)) < 1e-6 and abs(hy - sv.SIZES["close"][1]) < 1e-6
        assert 0 < hx - sv.R * tall and hx + sv.R * tall < sv.W and hy + sv.R * tall <= 1039, (side, hx, hy)


def test_props_drawn_once_named_by_slug():
    job, prompts, orig = Path(tempfile.mkdtemp()), [], pipeline.draw
    pipeline.draw = lambda prompt, ref, size=None: prompts.append(prompt) or b"png"
    try:
        skit = {"props": {"Glued Stapler!": "a stapler glued to a desk"}}
        assert sv.props(job, skit) == sv.props(job, skit) == {"Glued Stapler!": job / "props" / "glued-stapler.png"}
        assert sv.props(job, {"lines": []}) == {}  # skits from before props
    finally:
        pipeline.draw = orig
    assert prompts == [f"{sv.PROP_STYLE} a stapler glued to a desk"], prompts


def test_caption_wraps_inside_frame():
    ctx = cairo.Context(cairo.ImageSurface(cairo.FORMAT_RGB24, 10, 10))
    text = 'He said "SUPERCALIFRAGILISTICX" was the password 😂 and then he left'
    lines, size = sv.caption_layout(ctx, text, sv.CAPTION_SIZE)
    assert 1 <= len(lines) <= 3 and size <= sv.CAPTION_SIZE, (lines, size)
    sv.caption_font(ctx, size)
    assert all(ctx.text_extents(t).x_advance < 1000 for t in lines), lines
    assert "😂" not in "".join(lines)  # the caption font has no emoji: dropped, not drawn as boxes
    assert sv.capitalized("Subscribe, or mia pranks you. mr. grumble! Miami.", CAST) == (
        "Subscribe, or Mia pranks you. Mr. Grumble! Miami.")  # cast names as the cast spells them


def test_missing_location_uses_first_then_backdrop():
    kitchen, yard = Path("kitchen.png"), Path("yard.png")
    images = {"kitchen": kitchen, "yard": yard}
    assert sv.background_for("yard", images) == yard
    assert sv.background_for("attic", images) == kitchen
    assert sv.background_for("attic", {}) is None


@contextlib.contextmanager
def motion_stub(ready=True, fail=None, env="on"):
    """motion.ready and motion.render stubbed (the base copied to out, or fail raised); yields each render's
    (index.html, fps)."""
    calls, orig = [], (motion.ready, motion.render, os.environ.get("MOTION"))
    def render(folder, out, fps=30, cancelled=None):
        calls.append(((folder / "index.html").read_text(encoding="utf-8"), fps))
        if fail:
            raise fail
        shutil.copy(folder / "assets" / "base.mp4", out)
    motion.ready, motion.render, os.environ["MOTION"] = lambda: ready, render, env
    try:
        yield calls
    finally:
        motion.ready, motion.render = orig[:2]
        if orig[2] is None:
            os.environ.pop("MOTION")
        else:
            os.environ["MOTION"] = orig[2]


def test_motion_graphics_or_plain_captions():
    d = Path(tempfile.mkdtemp())
    skit = {"lines": [line("Ben", "Why is the fridge screaming?", "shocked"), line("Mia", "Me.", "smug", reveal=True)]}
    wavs = [wav(d / "0.wav", (0.5, 0.4)), wav(d / "1.wav", (0.5, 0.4))]
    blue = np.array([int(c * 255) for c in CAST["Ben"][0].color])

    def render(name, **stub):  # the video and whether frame 1 has Ben's caption, in his color, on the caption line
        job, said = d / name, []
        job.mkdir()
        with motion_stub(**stub) as calls:
            video = sv.render_skit(job, skit, CAST, wavs, said.append, images={}, prop_images={})
        frame = np.frombuffer(subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(video), "-frames:v", "1", "-f",
                                              "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True,
                                             check=True).stdout, np.uint8).reshape(1920, 1080, 3).astype(int)
        assert sorted(p.name for p in job.iterdir()) == ["video.mp4"], list(job.iterdir())  # no leftovers
        return (np.abs(frame[1100:1300] - blue).sum(axis=2) < 60).sum() > 500, calls, said

    captioned, calls, said = render("motion")
    assert not captioned and len(calls) == 1 and calls[0][1] == sv.FPS  # graphics over the bare picture, mouths in sync
    assert "screaming?</span>" in calls[0][0] and not any("failed" in s for s in said)
    captioned, calls, said = render("failed", fail=RuntimeError("HyperFrames failed: no Chrome"))
    assert captioned and len(calls) == 1
    assert "Motion graphics failed, plain captions instead: HyperFrames failed: no Chrome" in said, said
    captioned, calls, _ = render("off", env="off")
    assert captioned and not calls
    captioned, calls, _ = render("not set up", ready=False)
    assert captioned and not calls
    try:
        render("cancelled", fail=pipeline.Cancelled("cancelled"))
        raise AssertionError("Cancel was swallowed")
    except pipeline.Cancelled:
        assert not list((d / "cancelled").iterdir())
    skit["episode_label"] = "Full episode: Survive the Mothman Ep. 3"  # a Short cut from an episode closes on it
    _, calls, _ = render("episode")
    assert ">Full episode: Survive the Mothman Ep. 3<" in calls[0][0] and f">{sv.END_ASK}<" in calls[0][0]


def test_episode_short_end_card_without_motion():
    # With plain captions, a Short cut from an episode still closes on its card: the label and the subscribe ask as
    # the caption over its last END_S s. Other skits caption their lines to the end.
    d = Path(tempfile.mkdtemp())
    skit = {"lines": [line("Ben", "Why is the fridge screaming?", "shocked"), line("Jake", "Not me.", "smug")]}
    wavs = [wav(d / f"{n}.wav", (3.0, 0.4)) for n in range(2)]
    times = sv.spans([sv.line_seconds(w) for w in wavs])
    mouths = [sv.mouth_track(w) for w in wavs]
    end = next(f for f in range(1000) if f / sv.FPS >= times[-1][1] - sv.END_S)  # the card's first frame
    seen, orig = [], sv._caption
    sv._caption = lambda ctx, text, size, color: seen.append(text)
    try:
        for label in ("", "Full episode: Survive the Mothman Ep. 3"):
            seen.clear()
            for _ in sv._frames({**skit, "episode_label": label} if label else skit, CAST, {}, {}, times, mouths):
                pass
            card = f"Full episode: Survive the Mothman Ep. 3 — {sv.END_ASK}"
            assert seen[end - 1] == "Not me." and set(seen[end:]) == ({card} if label else {"Not me."}), seen[end - 2:]
            assert seen[0] == "Why is the fridge screaming?"
    finally:
        sv._caption = orig


def test_render_small_skit():
    d = Path(tempfile.mkdtemp()) / "a job"
    d.mkdir()
    skit = {"props": {"phone": "a phone ringing"},
            "lines": [line("Ben", "Why is the fridge screaming?", "shocked", "shake", sfx="sting"),
                      dict(line("Jake", "It was me all along.", "laughing", "fall", reveal=True), show="phone"),
                      line("Mia", "Subscribe!", "smug", "point")]}
    wavs = [wav(d / "0.wav", (0.3, 0.9), (0.6, 0.15)),  # a shout, then talk: peaks far above the average, as real lines
            wav(d / "1.wav", (1.0, 0.4)), wav(d / "2.wav", (0.6, 0.4))]
    phone = {"phone": solid_png(d / "phone.png")}
    with motion_stub(ready=False):  # the plain captions; test_motion_graphics_or_plain_captions has the graphics
        video = sv.render_skit(d, skit, CAST, wavs, images={}, prop_images=phone)
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                                       "stream=width,height,r_frame_rate:format=duration", "-of", "json", str(video)],
                                      capture_output=True, text=True, check=True).stdout)
    v = probe["streams"][0]
    assert (v["width"], v["height"], v["r_frame_rate"]) == (1080, 1920, "24/1"), v
    end = sv.spans([sv.line_seconds(w) for w in wavs], freeze_after=1)[-1][1]
    assert abs(float(probe["format"]["duration"]) - end) < 0.1, (probe["format"], end)
    assert abs(pipeline.loudness(video) + 14) < 0.6, pipeline.loudness(video)
    frame = np.frombuffer(subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(video), "-frames:v", "1", "-f",
                                          "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout,
                          np.uint8).reshape(1920, 1080, 3).astype(int)
    blue = np.array([int(c * 255) for c in CAST["Ben"][0].color])
    assert (np.abs(frame - blue).sum(axis=2) < 60).sum() > 500  # Ben's caption, in his color, from frame 1
    assert not (d / "raw.mp4").exists() and not (d / "mix.wav").exists()
    orange = np.array([255, 153, 0])
    reveal = sv.spans([sv.line_seconds(w) for w in wavs], freeze_after=1)[1]
    assert np.abs(rgb_at(video, sum(reveal) / 2, 540, 960) - orange).sum() < 60  # the reveal cuts to the phone
    thumb = sv.skit_thumbnail(d, skit, CAST, images={}, prop_images=phone)
    assert np.abs(rgb_at(thumb, 0, 40, 1500) - orange).sum() < 60  # on the phone the reveal shows


def test_shot_rules():
    # one small skit per rule of the plan: (lines, props with images, the line looked at, what its shot has)
    L, shout = line, lambda *a, **k: dict(line(*a, **k), tone="shout")
    wrap = lambda *a, **k: dict(line(*a, **k), show="wrap")
    base = [L("Ben", "a", "shocked"), L("Jake", "b")]  # Ben's cold close, then line 2's establishing two-shot
    cases = [
        (base + [L("Ben", "c", do="shrug")], 2, {"kind": "med"}),  # arms at the chest
        (base + [L("Ben", "c", do="facepalm")], 2, {"kind": "close"}),  # a face beat
        (base + [L("Ben", "c")], 2, {"kind": "med"}),  # neutral, doing nothing
        (base + [L("Ben", "c", "angry")], 2, {"kind": "close"}),  # a face
        ([L("Ben", "a", "shocked", "point")], 0, {"kind": "med", "partner": None}),  # pointing with no one there
        (base + [L("Ben", "c", do="pull")], 2, {"kind": "two", "with": None}),  # a pull mimes alone
        (base, 1, {"kind": "two", "with": "Ben"}),  # line 2 establishes
        (base + [L("Ben", "c", where="yard"), L("Jake", "d", where="yard")], 2, {"kind": "two", "with": "Jake"}),
        ([L("Ben", "a", "angry"), L("Ben", "b", "angry")], 1, {"kind": "med"}),  # no jump cut: close, then med
        ([L("Ben", "a"), L("Ben", "b")], 1, {"kind": "close"}),  # med, then close
        ([L("Jake", "a"), L("Ben", "b"), L("Ben", "c", do="shrug"), L("Ben", "d", do="shrug")], 3,
         {"kind": "two", "with": "Jake"}),  # med twice, arms too wide for a close: the wide
        (base + [L("Ben", "c", "angry"), L("Jake", "d", "angry"), L("Ben", "e"), L("Jake", "f", "angry")], 5,
         {"kind": "two"}),  # a wide after three singles
        (base + [L("Mia", "c", "smug", reveal=True), L("Ben", "d", "angry")], 3, {"kind": "two"}),  # not his face again
        # a wide after three singles counts an insert he is alone in
        ([wrap("Ben", "a", "shocked"), L("Jake", "b"), wrap("Ben", "c", do="pull"), L("Jake", "d", "angry"),
          L("Ben", "e", "angry"), L("Jake", "f", "angry")], 5, {"kind": "two"}),
        ([wrap("Ben", "a", "shocked"), wrap("Ben", "b", "angry")], 1, {"kind": "close", "prop": None}),  # prop, face
        (base + [L("Ben", "c", do="sneak")], 2, {"kind": "two", "move": "push"}),
        (base + [L("Mia", "c", "smug", "walk_in", reveal=True)], 2, {"kind": "two", "move": "snap", "snap_at": 0.8}),
        (base + [L("Mia", "c", "smug", "walk_out", reveal=True)], 2, {"kind": "two", "move": ""}),
        ([L("Ben", "a", "shocked"), L("Ben", "b", "smug", reveal=True)], 1, {"kind": "close", "move": "snap"}),
        ([L("Ben", "a", "shocked"), L("Ben", "b", "smug", "shrug", reveal=True)], 1, {"kind": "med", "move": ""}),
    ]
    for lines, n, want in cases:
        got = sv.shot_plan({"lines": lines}, frozenset({"wrap"}))[n]
        assert all(got[k] == v for k, v in want.items()), (lines[n], want, got)
    # Dutch tilts: at most MAX_TILTS, never on consecutive lines
    plan = sv.shot_plan({"lines": [L("Ben", k, "scared") for k in "abcde"]})
    assert [p["tilt"] for p in plan] == [True, False, True, False, False], plan
    # a take snaps on a shout or a hit, but never twice in a row
    plan = sv.shot_plan({"lines": [L("Ben", "a"), L("Jake", "b"), shout("Ben", "c", "shocked"),
                                   shout("Jake", "d", "shocked"), L("Ben", "e", "angry", sfx="bonk")]})
    assert [(p["kind"], p["move"]) for p in plan] == [("med", ""), ("two", ""), ("close", "snap"), ("close", ""),
                                                       ("close", "snap")], plan
    assert plan[4]["shake"] == [0.0]  # on the hit


def test_no_partner_before_he_walks_in():
    skit = {"lines": [line("Ben", "a", "shocked", "point"), line("Ben", "b", "angry"), line("Mia", "c", do="walk_in"),
                      line("Ben", "You d", do="point")]}
    plan = sv.shot_plan(skit)
    assert [p["partner"] for p in plan] == [None, None, "Ben", "Mia"], plan
    assert plan[0]["kind"] == "med" and plan[3]["kind"] == "two" and plan[3]["with"] == "Mia"


def test_screen_side_newcomer_takes_the_other_side():
    sides = sv.home_sides({"lines": [line("Ben", "a"), line("Jake", "b"), line("Mia", "c")]})
    assert sides == {"Ben": -1, "Jake": 1, "Mia": -1}
    assert sv.screen_side(sides, "Mia", "Ben") == 1 and sv.screen_side(sides, "Ben", "Mia") == -1  # Ben was first
    assert sv.screen_side(sides, "Mia", "Jake") == -1 and sv.screen_side(sides, "Jake", "Mia") == 1
    assert sv.screen_side(sides, "Mia", None) == -1 and sv.screen_side(sides, "Ben", "Jake") == -1


def test_cuts():
    L = line
    # a J-cut: a new speaker's close doing nothing comes in LEAD early, while the cut before still lasts MIN_CUT
    skit = {"lines": [L("Ben", "a"), L("Jake", "b"), L("Ben", "c", "angry"), L("Jake", "d", "angry", "facepalm"),
                      L("Ben", "e", "angry")]}
    edit = sv.cuts(skit, sv.shot_plan(skit), [(0, 1), (1.15, 2.15), (2.3, 3.3), (3.45, 3.95), (4.1, 5.1)])
    assert [(round(s, 6), c["kind"], c["line"]) for s, c in edit] == [
        (0, "med", 0), (1.15, "two", 1), (2.05, "close", 2), (3.45, "close", 3), (4.1, "close", 4)], edit
    # a take J-cuts in, but its snap still lands on his shout; a reveal never J-cuts
    take = {"lines": [L("Ben", "a", "shocked"), L("Jake", "b", do="shrug"), L("Ben", "c", do="shrug"),
                      dict(L("Jake", "d", "angry"), tone="shout")]}
    times = sv.spans([2.0] * 4)
    s, c = sv.cuts(take, sv.shot_plan(take), times)[-1]
    assert c["move"] == "snap" and abs(s - (times[3][0] - sv.LEAD)) < 1e-9 and abs(c["snap_at"] - sv.LEAD) < 1e-9
    assert sv.camera(c, sv.LEAD - 0.01)[0] == 0.0  # still wide open until the voice
    times = sv.spans([2.0] * 3, freeze_after=2)
    for where, reactor in (("attic", None), ("office", "Jake")):
        # alone in the attic, her reveal close J-cuts no more; in the office the reactor is Jake, who is there, not
        # Ben, whose lines are all in the kitchen
        rev = {"lines": [L("Ben", "a", "shocked"), L("Jake", "b", do="shrug", where="office"),
                         L("Mia", "c", "smug", reveal=True, where=where)]}
        edit = sv.cuts(rev, sv.shot_plan(rev), times)
        assert next(s for s, c in edit if c["line"] == 2) == times[2][0], edit
        assert next((c["who"] for _, c in edit if c.get("react")), None) == reactor, edit
    # a fall cuts to his face on the floor as he lands, the landing's shake on it, when there is time for it
    fall = {"lines": [L("Ben", "a", "shocked", "fall", sfx="bonk")]}
    edit = sv.cuts(fall, sv.shot_plan(fall), [(0.0, 1.2)])
    assert [s for s, _ in edit] == [0.0, sv.FALL_LAND] and edit[1][1]["floor"] and edit[1][1]["kind"] == "close"
    assert edit[0][1]["shake"] == [] and edit[1][1]["shake"] == [0.0] and edit[1][1]["line"] == 0
    short = sv.cuts(fall, sv.shot_plan(fall), [(0.0, 0.9)])
    assert len(short) == 1 and short[0][1]["shake"] == [sv.FALL_LAND]  # no time: the wide shakes as he lands
    # a wide held past SPLIT cuts to his face halfway, his arms' action left out of the close
    push = {"props": {"x": "x"}, "lines": [L("Ben", "a"), dict(L("Jake", "b", "angry", "push"), show="x")]}
    edit = sv.cuts(push, sv.shot_plan(push, frozenset({"x"})), sv.spans([1.0, 4.0]))
    (s1, c1), (s2, c2) = edit[1:]
    assert c1["kind"] == "insert" and (c2["kind"], c2["who"], c2["do"]) == ("close", "Jake", "none")
    assert abs(s2 - (s1 + 2.0)) < 1e-9 and len(sv.cuts(push, sv.shot_plan(push), sv.spans([1.0, 2.9]))) == 2

    def hook(do: str, seconds: float) -> list[tuple[float, dict]]:
        s = {"lines": [dict(L("Ben", "a", "shocked", do), show="x")]}
        return sv.cuts(s, sv.shot_plan(s, frozenset({"x"})), [(0.0, seconds)])
    # line 1's insert, then the victim's take: tilted, snapping when the action allows, past half the line
    assert [(round(s, 6), c["kind"], c["move"], c["tilt"]) for s, c in hook("none", 4.0)] == [
        (0, "insert", "hook", False), (2.2, "close", "snap", True)]
    assert hook("none", 1.75)[1][0] == 1.0 and hook("jump", 2.0)[1][1]["move"] == "snap"
    assert hook("shake", 2.0)[1][1]["move"] == "" and len(hook("point", 2.9)) == len(hook("none", 1.6)) == 1
    # the reveal: on the sting, line 1's victim shocked, snapping in, shaking, mouth shut
    rev = {"lines": [L("Ben", "a", "shocked"), L("Jake", "b"), L("Mia", "c", "smug", reveal=True), L("Ben", "d")]}
    times = sv.spans([1.0] * 4, freeze_after=2)
    s, c = next((s, c) for s, c in sv.cuts(rev, sv.shot_plan(rev), times) if c.get("react"))
    assert s == times[2][1] and (c["who"], c["face"], c["shake"], c["move"], c["line"], c["side"]) == (
        "Ben", "shocked", [0.0], "snap", 2, -1), c
    rev = {"lines": [L("Ben", "a", "shocked"), L("Jake", "b"), L("Ben", "c", "shocked", reveal=True)]}
    _, c = next((s, c) for s, c in sv.cuts(rev, sv.shot_plan(rev), sv.spans([1.0] * 3)) if c.get("react"))
    assert (c["who"], c["face"], c["side"]) == ("Jake", "smug", 1)  # the victim found it: the prankster's smug
    # a long cut with no move pushes in, but a two-shot holding still on a body that moves doesn't
    skit = {"lines": [L("Ben", "a"), L("Jake", "b", do="fall"), L("Ben", "c", "angry", sfx="crash")]}
    edit = sv.cuts(skit, sv.shot_plan(skit), sv.spans([2.5] * 3))
    assert [(c["kind"], c["move"], c["zmax"]) for _, c in edit] == [
        ("med", "push", sv.PUSH_MAX), ("two", "", 1.0), ("close", "", 1.0), ("close", "snap", sv.ZOOM)], edit
    assert edit[3][1]["shake"] == [sv.LEAD]  # a J-cut: the crash's shake still on the voice


def test_camera_moves():
    shot = lambda **k: {"kind": "two", "side": -1, "move": "", "snap_at": 0.0, "dur": 2.0, "shake": [], "tilt": False,
                        **k}
    hook = [sv.camera(shot(kind="insert", move="hook"), st)[1] for st in np.linspace(0, 2.0, 25)]
    assert hook[0] == 1.0 and all(a < b for a, b in zip(hook, hook[1:])) and abs(hook[-1] - 1.10) < 1e-9, hook
    snap = shot(move="snap", snap_at=0.8)
    assert sv.camera(snap, 0.8)[1] == 1.0 and abs(sv.camera(snap, 0.8 + sv.SNAP_S)[1] - sv.ZOOM) < 1e-9
    assert sv.camera(shot(kind="close", move="snap"), sv.SNAP_S)[:2] == (1.0, 1.0)  # a close snaps its size, not z
    push = [sv.camera(shot(move="push"), st)[1] for st in (0, 1, 2, 10)]
    assert np.allclose(push, [1.0, 1.035, 1.07, sv.PUSH_MAX]), push
    shaken = shot(shake=[0.5])
    assert any(sv.camera(shaken, 0.5)[3:]) and sv.camera(shaken, 0.49)[3:] == sv.camera(shaken, 0.81)[3:] == (0, 0)
    assert sv.camera(shot(kind="close", tilt=True), 0)[2] == sv.TILT  # left of frame, facing right: tips right
    assert sv.camera(shot(kind="close", side=1, tilt=True), 0)[2] == -sv.TILT


def test_background_covers_the_frame():
    # through every snap, push, tilt and shake, the background (or prop) still covers all four corners: no black edge
    for kind, side in itertools.product(("two", "insert", "med", "close", "floor"), (-1, 1)):
        single, floor = kind in ("med", "close"), kind == "floor"
        for e, z, deg, (dx, dy) in itertools.product((0, 1) if kind == "close" else (0,),
                                                     (1.0,) if floor else (1.0, 1.1, 1.2),
                                                     (0, -sv.TILT, sv.TILT) if single else (0,),
                                                     [(0, 0)] if floor else itertools.product((-22, 0, 22), repeat=2)):
            _, b = sv.view({"kind": "close" if floor else kind, "side": side, "floor": floor}, e, z, deg, dx, dy)
            b.invert()
            for x, y in (b.transform_point(*c) for c in ((0, 0), (sv.W, 0), (0, sv.H), (sv.W, sv.H))):
                assert -0.5 <= x <= sv.W + 0.5 and -0.5 <= y <= sv.H + 0.5, (kind, side, e, z, deg, dx, dy, x, y)


def test_cover_written_whole():
    # The cover and its soft copy are made under a name of their own and moved into place whole: a render reading the
    # season's copy meanwhile never meets half of one, and no temporary file stays behind.
    d = Path(tempfile.mkdtemp())
    src = solid_png(d / "room.png", (0.2, 0.3, 0.4))
    seen, run = [], sv.subprocess.run

    def spy(args, **kw):
        seen.append(Path(args[-1]))
        return run(args, **kw)
    sv.subprocess.run = spy
    try:
        first = bytes(sv._cover(src).get_data())
        sv._cover(src, soft=True)
        assert bytes(sv._cover(src).get_data()) == first  # read back from the cover, the same picture
    finally:
        sv.subprocess.run = run
    assert len(seen) == 2 and all(p.parent == d and p.suffix == ".png" and p.name not in (
        "room.cover.png", "room.soft.png") for p in seen), seen
    assert sorted(f.name for f in d.iterdir()) == ["room.cover.png", "room.png", "room.soft.png"]


def test_cover_kept_when_another_render_holds_it():
    # Windows: os.replace fails (PermissionError) when another render made the same cover meanwhile and has it open.
    # Its copy is kept and the temporary one deleted; with no cover at all, the error stands.
    d = Path(tempfile.mkdtemp())
    src = solid_png(d / "room.png", (0.2, 0.3, 0.4))
    replace = sv.os.replace

    def held(tmp, png):
        Path(png).write_bytes(Path(tmp).read_bytes())  # the other render's, the same bytes
        raise PermissionError(13, "The process cannot access the file because it is being used by another process")
    sv.os.replace = held
    try:
        sv._cover(src)
        assert sorted(f.name for f in d.iterdir()) == ["room.cover.png", "room.png"]  # no temporary copy left
        sv.os.replace = lambda tmp, png: (_ for _ in ()).throw(PermissionError(13, "denied"))
        try:
            sv._cover(src, soft=True)  # nothing to keep
            raise AssertionError("no cover at all, and no error")
        except PermissionError:
            pass
        assert sorted(f.name for f in d.iterdir()) == ["room.cover.png", "room.png"]
    finally:
        sv.os.replace = replace


def test_camera_scene_edit():
    # the fixture's edit with the invisible-wall job's line lengths: the spec's shot list
    skit = sk.parse_skit((Path(__file__).parent / "channels" / "skits" / "camera_scene.json").read_text(
        encoding="utf-8"), CAST)
    times = sv.spans([2.704, 1.30075, 2.388125, 1.830958, 2.239458, 1.80575, 3.989458, 2.384333, 2.5705, 2.07425,
                      2.763708], freeze_after=9)
    edit = sv.cuts(skit, sv.shot_plan(skit, frozenset(skit["props"])), times)
    got = [(s, "floor" if c.get("floor") else "react" if c.get("react") else c["kind"], c["who"], c["move"])
           for s, c in edit]
    want = [(0.0, "insert", "Ben", "hook"), (0.5, "floor", "Ben", ""), (2.854, "two", "Jake", ""),
            (4.305, "insert", "Ben", ""), (6.593, "close", "Jake", ""), (8.824, "close", "Ben", ""),
            (11.213, "med", "Jake", ""), (13.169, "insert", "Ben", "push"), (15.164, "close", "Ben", ""),
            (17.309, "two", "Jake", ""), (19.843, "close", "Ben", "push"), (22.563, "insert", "Mia", "snap"),
            (24.638, "react", "Ben", "snap"), (25.288, "two", "Ben", "push")]
    assert len(got) == len(want) and all(abs(g[0] - w[0]) < 1e-3 and g[1:] == w[1:] for g, w in zip(got, want)), got
    shots = [c for _, c in edit]
    assert shots[0]["shake"] == [] and shots[1]["shake"] == [0.0]  # he lands on the floor take, shaking
    assert shots[2]["with"] == "Ben" and shots[3]["with"] == "Jake" and shots[4]["line"] == 3  # the pair stays
    assert shots[8]["do"] == "none" and shots[13]["with"] == "Mia"  # the push's face; the pair after the reveal
    assert [c["tilt"] for c in shots] == [i == 5 for i in range(14)]  # Ben's shake
    assert shots[11]["snap_at"] == 0.8 and shots[11]["side"] == 1  # Mia walks in from the right, then the snap
    assert shots[11]["with"] == "Ben"  # her reveal shares the frame with the victim
    assert (shots[12]["face"], shots[12]["shake"], shots[12]["side"]) == ("shocked", [0.0], -1)


def test_mix_lands_a_falls_bonk():
    d = Path(tempfile.mkdtemp())
    skit = {"lines": [line("Ben", "a", "shocked", "fall", sfx="bonk"), line("Jake", "b", sfx="bonk")]}
    wavs = [wav(d / f"{n}.wav", (1.0, 0.0)) for n in range(2)]
    times = sv.spans([1.0, 1.0])
    music, sound = sv._music, sv.sfx.sound
    try:
        sv._music = lambda seconds, seed: np.zeros(int(seconds * sv.RATE), np.float32)
        sv.sfx.sound = lambda name: np.ones(1, np.float32) if name == "bonk" else np.zeros(0, np.float32)
        out = sv._mix(skit, wavs, times, "seed")
    finally:
        sv._music, sv.sfx.sound = music, sound
    # the fall's as he lands, the other on the voice
    assert list(np.flatnonzero(out)) == [int(sv.FALL_LAND * sv.RATE), int(times[1][0] * sv.RATE)], np.flatnonzero(out)


def test_drawn_at_a_size():
    job, sizes, orig = Path(tempfile.mkdtemp()), [], pipeline.draw
    pipeline.draw = lambda prompt, ref, size: sizes.append(size) or b"png"
    try:
        sv._drawn(job, "style", {"road": "a road"}, pipeline.WIDE)  # an episode's
        sv._drawn(job, "style", {"hall": "a hall"})  # a Short's
    finally:
        pipeline.draw = orig
    assert sizes == [pipeline.WIDE, (pipeline.IMAGE_W, pipeline.IMAGE_H)], sizes


def test_narrated_mouth_shut():
    # Lantern's hero acts each line while the narrator speaks it: his mouth stays shut, as on a silent line
    d = Path(tempfile.mkdtemp())
    loud, quiet = sv.mouth_track(wav(d / "loud.wav", (0.5, 0.5))), sv.mouth_track(wav(d / "quiet.wav", (0.5, 0.0)))
    frames = lambda ln, mouth: [hashlib.md5(f).digest() for f in sv._frames({"lines": [ln]}, CAST, {}, {},
                                                                              [(0.0, 0.5)], [mouth], captions=False)]
    said = line("Ben", "a", "shocked")
    assert frames(dict(said, narrated=True), loud) == frames(said, quiet)
    assert frames(said, loud) != frames(said, quiet)  # spoken, it opens


def test_music_per_chapter():
    # an episode's music changes track at each chapter (the next track each time), to the chapter's mood, crossfaded
    # over a second; without moods every chapter's is comedy; a Short keeps one comedy track
    d = Path(tempfile.mkdtemp())
    skit = {"lines": [line("Ben", "a"), line("Jake", "b")]}
    wavs = [wav(d / f"{n}.wav", (1.0, 0.0)) for n in range(2)]
    times, calls = [(0.0, 4.9), (5.1, 10.0)], []

    def music(seconds, seed, k=0, mood="comedy"):  # track k plays at level k + 1
        calls.append((round(seconds, 3), seed, k, mood))
        return np.full(int(seconds * sv.RATE), k + 1, np.float32)

    orig = sv._music, sv.sfx.sound
    try:
        sv._music, sv.sfx.sound = music, lambda name: np.zeros(0, np.float32)
        out = sv._mix(skit, wavs, times, "ep", chapters=[0, 5], moods=["eerie", "tense"])
        assert calls == [(6.0, "ep", 0, "eerie"), (5.0, "ep", 1, "tense")], calls
        at = lambda s: out[int(s * sv.RATE)] / sv.BGM_VOLUME
        assert abs(at(2) - 1) < 1e-3 and abs(at(5.5) - 1.5) < 1e-2 and abs(at(8) - 2) < 1e-3, (at(2), at(5.5), at(8))
        calls.clear()
        sv._mix(skit, wavs, times, "ep", chapters=[0, 5])
        assert calls == [(6.0, "ep", 0, "comedy"), (5.0, "ep", 1, "comedy")], calls
        calls.clear()
        sv._mix(skit, wavs, times, "ep")
        assert calls == [(10.0, "ep", 0, "comedy")], calls  # as today
        calls.clear()
        sv._mix({**skit, "mood": "eerie"}, wavs, times, "ep")  # a Short cut from an episode: its chapter's mood
        assert calls == [(10.0, "ep", 0, "eerie")], calls
    finally:
        sv._music, sv.sfx.sound = orig


def tone_mp3(path: Path, hz: int) -> Path:
    """2 s of a hz tone as an mp3; 0 Hz is silence."""
    src = f"sine=frequency={hz}" if hz else "anullsrc=r=44100:cl=mono"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", src, "-t", "2", "-ac", "1", str(path)],
                   check=True)
    return path


def bgm(folder: Path, **moods: int) -> Path:
    """A bgm folder with one track per mood, <mood>_01.mp3, each a tone of its hz."""
    folder.mkdir(parents=True)
    for mood, hz in moods.items():
        tone_mp3(folder / f"{mood}_01.mp3", hz)
    return folder


def test_music_mood_falls_back_to_comedy():
    folder, orig = bgm(Path(tempfile.mkdtemp()) / "bgm", comedy=440, eerie=0), pipeline.bgm_folder
    loud = lambda x: float(np.sqrt(np.mean(x ** 2))) > 0.01  # ffmpeg's tone is at 1/8: RMS 0.084
    try:
        pipeline.bgm_folder = lambda: folder
        assert not loud(sv._music(1.0, "s", mood="eerie"))  # its own track
        assert loud(sv._music(1.0, "s", mood="haunted")) and loud(sv._music(1.0, "s"))  # none of its own: comedy's
        assert loud(sv._music(1.0, "s", mood="../bgm/eerie"))  # Gemini's word, never a path: unknown, comedy's
    finally:
        pipeline.bgm_folder = orig


def landscape(*args: str, **env: str) -> str:
    """The stdout of python args, run in a child with SKIT_PROFILE=landscape, as episode_video.py runs it (this
    process imported skit_video in portrait, as the dashboard does). VOICE_FILE is set for Lantern's cast; env adds
    more."""
    proc = subprocess.run([sys.executable, *args], cwd=HERE, capture_output=True, text=True,
                          env={**os.environ, "SKIT_PROFILE": "landscape", "VOICE_FILE": "narrator.wav", **env})
    assert proc.returncode == 0, proc.stderr[-3000:]
    return proc.stdout


def test_landscape_profile_in_a_child():
    assert landscape("-c", "import skit_video as v; print(v.W, v.H, v.CAPTION_Y)").split() == ["1920", "1080", "990"]
    assert (sv.W, sv.H) == (1080, 1920)  # here the Shorts stay vertical


def room_png(path: Path) -> Path:
    """A tiny 16:9 room: a wall with a window, the floor in the lower third."""
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, 160, 90)
    ctx = cairo.Context(s)
    for rgb, rect in (((0.78, 0.72, 0.6), (0, 0, 160, 60)), ((0.55, 0.38, 0.25), (0, 60, 160, 30)),
                      ((0.6, 0.75, 0.9), (100, 12, 30, 24))):
        ctx.set_source_rgb(*rgb)
        ctx.rectangle(*rect)
        ctx.fill()
    s.write_to_png(str(path))
    return path


def landscape_fit() -> None:
    """test_landscape_figures_fit's half run in its landscape child: Lantern's hero and Jake through line 1's insert,
    the close snapping in on him, a two-shot and a pushed medium. Each figure's ink stays 20 px inside the frame (a
    single's body may run off the bottom, as a medium's does), every head centre 120 px or more above the caption
    line, a single's whole face in frame. Saves the two-shot to out/landscape.png."""
    import series
    assert (sv.W, sv.H) == (1920, 1080)
    test_background_covers_the_frame()  # the same check, at 16:9
    d = Path(tempfile.mkdtemp())
    cast = {"You": (series.HERO, ""), "Jake": CAST["Jake"]}
    skit = {"props": {"clue": "a muddy footprint"},
            "lines": [dict(line("You", "Something moved.", "shocked", where="room"), show="clue"),
                      line("Jake", "You did this!", "angry", "point", where="room"),
                      line("You", "Not me.", do="shrug", where="room")]}
    times = sv.spans([2.0, 1.0, 2.6])
    edit = sv.cuts(skit, sv.shot_plan(skit, frozenset({"clue"})), times)
    starts = [s for s, _ in edit]
    assert [c["kind"] for _, c in edit] == ["insert", "close", "two", "med"], edit
    assert [c["move"] for _, c in edit] == ["hook", "snap", "", "push"], edit
    pad, figures, orig = 600, [], sv.draw_character

    def spy(ctx, who, pose, x, feet, tall):  # draws, and inks a mask pad px bigger than the frame on each side
        orig(ctx, who, pose, x, feet, tall)
        s = cairo.ImageSurface(cairo.FORMAT_A8, sv.W + 2 * pad, sv.H + 2 * pad)
        mask = cairo.Context(s)
        mask.translate(pad, pad)
        mask.transform(ctx.get_matrix())
        orig(mask, who, pose, x, feet, tall)
        s.flush()
        a = np.frombuffer(s.get_data(), np.uint8).reshape(s.get_height(), s.get_stride())[:, :s.get_width()] > 0
        rows, cols = np.flatnonzero(a.any(axis=1)) - pad, np.flatnonzero(a.any(axis=0)) - pad
        lean, drop = sv.stickman._tilt(pose.action, pose.t)
        r, f, m = math.radians(lean), -1 if pose.facing < 0 else 1, ctx.get_matrix()
        head = ctx.user_to_device(x - f * sv.stickman.HEAD_Y * math.sin(r) * tall,
                                  feet + (sv.stickman.HEAD_Y * math.cos(r) + drop) * tall)
        figures.append((who.name, rows[[0, -1]], cols[[0, -1]], head, sv.R * tall * math.hypot(m.xx, m.yx)))

    sv.draw_character, still, seen = spy, round(sum(times[1]) / 2 * sv.FPS), set()
    try:
        images, props = {"room": room_png(d / "room.png")}, {"clue": solid_png(d / "clue.png", (0.3, 0.25, 0.2))}
        for f, frame in enumerate(sv._frames(skit, cast, images, props, times, [[2] * 99] * 3, captions=False)):
            kind = edit[bisect.bisect_right(starts, f / sv.FPS + 1e-9) - 1][1]["kind"]
            whole = kind in ("two", "insert")
            for who, (top, bottom), (left, right), (hx, hy), rad in figures:
                seen.add((kind, who))
                where = (f, kind, who, top, bottom, left, right, hx, hy, rad)
                assert 20 <= left and right < sv.W - 20 and 20 <= top and (bottom < sv.H - 20 or not whole), where
                assert hy <= sv.CAPTION_Y - 120, where
                assert whole or (20 <= hx - rad and hx + rad < sv.W - 20 and 20 <= hy - rad), where  # the face
            figures.clear()
            if f == still:
                (HERE / "out").mkdir(exist_ok=True)
                cairo.ImageSurface.create_for_data(bytearray(frame), cairo.FORMAT_RGB24, sv.W, sv.H).write_to_png(
                    str(HERE / "out" / "landscape.png"))
    finally:
        sv.draw_character = orig
    assert seen == {("insert", "You"), ("close", "You"), ("two", "You"), ("two", "Jake"), ("med", "You")}, seen


def test_landscape_figures_fit():
    assert landscape("-c", "import test_skit_video as t; t.landscape_fit(); print('fit')").split()[-1:] == ["fit"]


def landscape_end() -> None:
    """test_landscape_end_window's half in its landscape child: an episode's end screen holds the left third, so from
    end_at every face drawn (an insert, singles, a two-shot, a fall and its floor take) lies in the right two-thirds,
    still whole in frame; before it, the same edit puts faces in the left third."""
    import series
    d = Path(tempfile.mkdtemp())
    cast = {"You": (series.HERO, ""), "Jake": CAST["Jake"]}
    skit = {"props": {"clue": "a muddy footprint"},
            "lines": [dict(line("You", "Something moved.", "shocked", where="room"), show="clue"),
                      line("Jake", "You did this!", "angry", "point", where="room"),
                      line("You", "Not me.", do="shrug", where="room"),
                      line("Jake", "Look out behind you!", "scared", "fall", where="room"),
                      line("You", "I am not touching that.", "scared", "hands_up", where="room")]}
    times = sv.spans([2.0, 2.0, 1.6, 2.6, 2.0])
    edit = sv.cuts(skit, sv.shot_plan(skit, frozenset({"clue"})), times)
    starts = [s0 for s0, _ in edit]
    faces, orig, floor = [], sv.draw_character, [False]

    def spy(ctx, who, pose, x, feet, tall):  # the head's centre and radius on the frame, as landscape_fit finds them
        orig(ctx, who, pose, x, feet, tall)
        lean, drop = sv.stickman._tilt(pose.action, pose.t)
        r, k, m = math.radians(lean), -1 if pose.facing < 0 else 1, ctx.get_matrix()
        hx, hy = ctx.user_to_device(*((x - k * sv.HEAD * tall, feet - sv.R * tall) if floor[0] else  # lying, as placed
                                      (x - k * sv.stickman.HEAD_Y * math.sin(r) * tall,
                                       feet + (sv.stickman.HEAD_Y * math.cos(r) + drop) * tall)))
        faces.append((who.name, hx, hy, sv.R * tall * math.hypot(m.xx, m.yx)))

    sv.draw_character = spy
    images, props = {"room": room_png(d / "room.png")}, {"clue": solid_png(d / "clue.png", (0.3, 0.25, 0.2))}
    try:
        left, seen = [], set()
        for end_at in (None, 0.0):
            frames = sv._frames(skit, cast, images, props, times, [[2] * 99] * 5, captions=False, end_at=end_at)
            for f in range(round(times[-1][1] * sv.FPS)):
                shot = edit[bisect.bisect_right(starts, f / sv.FPS + 1e-9) - 1][1]
                floor[0] = bool(shot.get("floor"))
                next(frames)
                if end_at is None:
                    left += [face for face in faces if face[1] - face[3] < sv.W / 3]
                    faces.clear()
                    continue
                seen.add("floor" if floor[0] else shot["kind"])
                for who, hx, hy, rad in faces:
                    assert sv.W / 3 <= hx - rad and hx + rad <= sv.W and 0 <= hy - rad, (f, who, hx, hy, rad)
                faces.clear()
        assert left, "the test edit never puts a face in the left third"
        assert {"insert", "two", "floor", "close", "med"} <= seen, seen
    finally:
        sv.draw_character = orig


def test_landscape_end_window():
    assert landscape("-c", "import test_skit_video as t; t.landscape_end(); print('clear')").split()[-1:] == ["clear"]


def test_plain_cli():
    # an episode's picture and sound: plain.json drawn by the CLI in a landscape child, 16:9 with no captions over the
    # mix, as long as its lines, the music of each chapter's mood
    home = Path(tempfile.mkdtemp())
    bgm(home / "storage" / "bgm", comedy=0, eerie=220, tense=440)
    job = Path(tempfile.mkdtemp()) / "an episode"
    job.mkdir()
    wavs = [wav(job / f"{n:02d}.wav", (2.0, 0.0)) for n in (1, 2)]
    times = sv.spans([sv.line_seconds(w) for w in wavs])
    lines = [dict(line("You", "Day 9. The calls stopped at midnight.", "scared", where="road"), narrated=True),
             dict(line("You", "So you walk out into the dark.", do="walk_out", where="road"), narrated=True)]
    (job / "plain.json").write_text(json.dumps(
        {"cast": "lantern", "skit": {"lines": lines}, "wavs": [w.name for w in wavs], "times": times, "images": {},
         "props": {}, "chapters": [0, times[1][0]], "moods": ["eerie", "tense"], "end_at": times[1][0]}),
        encoding="utf-8")
    landscape("skit_video.py", "--plain", str(job), MPT_HOME=str(home))
    video = job / "plain.mp4"
    # chapter 2, past its crossfade: the tense track's 440 Hz (eerie's is 220, comedy's silent)
    sound = np.frombuffer(subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(times[1][0] + 1.2), "-t", "0.7",
                                          "-i", str(video), "-f", "f32le", "-ac", "1", "-ar", "44100", "-"],
                                         capture_output=True, check=True).stdout, np.float32)
    hz = np.argmax(np.abs(np.fft.rfft(sound))) * 44100 / len(sound)
    assert abs(hz - 440) < 5 and np.sqrt(np.mean(sound ** 2)) > 0.01, hz
    streams = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,r_frame_rate,duration", "-of",
         "json", str(video)], capture_output=True, text=True, check=True).stdout)["streams"]
    v, a = (next(s for s in streams if s["codec_type"] == k) for k in ("video", "audio"))
    assert (v["width"], v["height"], v["r_frame_rate"]) == (1920, 1080, "24/1"), v
    assert abs(float(a["duration"]) - times[-1][1]) < 0.1, (a, times)
    assert sorted(p.name for p in job.iterdir()) == ["01.wav", "02.wav", "plain.json", "plain.mp4"]  # no leftovers
    # no captions: as he walks out, whole and above it, the caption band (990) has no black outline
    frame = np.frombuffer(subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(sum(times[1]) / 2), "-i",
                                          str(video), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                         capture_output=True, check=True).stdout, np.uint8).reshape(1080, 1920, 3)
    assert (frame[930:1050].astype(int).sum(axis=2) < 150).sum() < 50


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
