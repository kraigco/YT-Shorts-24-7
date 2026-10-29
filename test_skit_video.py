import itertools, json, math, subprocess, tempfile
from pathlib import Path

import cairo
import numpy as np
import scipy.io.wavfile

import pipeline
import skit as sk
import skit_video as sv
from stickman import Pose

CAST = sk.load_cast(Path(__file__).parent / "channels" / "skits" / "cast.json")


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
    assert plan[0]["kind"] == "close" and plan[0]["who"] == "Ben" and not plan[0]["zoom"]
    assert plan[1]["kind"] == "two" and plan[1]["with"] == "Ben"  # a fall needs the whole body and someone to see it
    assert plan[2]["zoom"] and plan[2]["kind"] == "close"


def test_shot_plan_cuts_to_the_prop_shown():
    skit = {"props": {"wrap": "plastic wrap over a doorway", "stapler": "a stapler in jelly"},
            "lines": [dict(line("Ben", "Who wrapped the door?", "shocked", "point"), show="wrap"),
                      line("Jake", "Not me.", do="point"), line("Ben", "Hmm."),
                      dict(line("Mia", "Me. And your stapler.", "smug", reveal=True), show="stapler"),
                      dict(line("Jake", "What's that?"), show="sofa")]}  # a prop not in the skit: no insert
    plan = sv.shot_plan(skit, frozenset({"wrap", "stapler"}))
    assert [p["kind"] for p in plan] == ["insert", "two", "close", "insert", "close"], plan
    assert plan[0]["prop"] == "wrap" and plan[0]["with"] is None and plan[3]["zoom"] and plan[3]["prop"] == "stapler"
    assert plan[1]["with"] == "Ben"  # pointing needs whom he points at in frame
    assert [p["kind"] for p in sv.shot_plan(skit)] == ["two", "two", "close", "close", "close"]  # no images yet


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
    assert [f[0][:2] for f in drawn(skit)] == [("Ben", 1), ("Jake", -1), ("Jake", -1), ("Ben", 1)]


def test_two_shot_on_home_sides_facing_each_other():
    skit = {"lines": [line("Ben", "a"), line("Jake", "b", do="point"), line("Mia", "c"), line("Ben", "d"),
                      line("Mia", "e", do="point")]}
    where = lambda frame: [(name, facing, "left" if x < sv.W / 2 else "right") for name, facing, x in frame]
    frames = drawn(skit)
    assert where(frames[1]) == [("Ben", 1, "left"), ("Jake", -1, "right")], frames[1]  # Jake points across at Ben
    # Mia and Ben both start on the left: Mia keeps hers, Ben takes the right
    assert where(frames[4]) == [("Ben", -1, "right"), ("Mia", 1, "left")], frames[4]


def test_insert_shows_only_the_speaker_facing_the_prop():
    skit = {"props": {"phone": "a phone"}, "lines": [line("Ben", "a"), dict(line("Jake", "b", do="point"), show="phone")]}
    phone = solid_png(Path(tempfile.mkdtemp()) / "phone.png")
    (name, facing, x), = drawn(skit, {"phone": phone})[1]
    assert (name, facing) == ("Jake", -1) and x > sv.W / 2  # on his side, pointing at it


def ink(who, pose: Pose, x: float, feet: float, tall: float, zoom_y: float | None) -> np.ndarray:
    """Where one figure inks, drawn for real at half size, through the reveal's zoom when zoom_y."""
    s = cairo.ImageSurface(cairo.FORMAT_A8, sv.W // 2, sv.H // 2)
    ctx = cairo.Context(s)
    ctx.scale(0.5, 0.5)
    if zoom_y is not None:
        ctx.translate(sv.W / 2, zoom_y)
        ctx.scale(sv.ZOOM, sv.ZOOM)
        ctx.translate(-sv.W / 2, -zoom_y)
    sv.stickman.draw_character(ctx, who, pose, x, feet, tall)
    s.flush()
    return np.frombuffer(s.get_data(), np.uint8).reshape(sv.H // 2, s.get_stride())[:, :sv.W // 2] > 0


def test_whole_body_shots_stay_in_frame_and_apart():
    # every action (a push's arms, a pull's lean, ...): in frame through the reveal's zoom, clear of the partner and of
    # an insert's prop. Mia's ponytail sticks out behind, Jake's cap in front: the widest pair.
    mia, jake = CAST["Mia"][0], CAST["Jake"][0]
    actions = set(sv.stickman.ACTIONS) | {"pull", "push", "sneak", "laugh", "wave"}
    for action, kind, zoom in itertools.product(sorted(actions - {"walk_in", "walk_out"}), ("two", "insert"),
                                                (False, True)):
        shot, zoom_y = {"kind": kind, "zoom": zoom}, sv.ZOOM_Y[kind] if zoom else None
        for lt in (1.0,) if action == "fall" else (0.0, 0.3, 0.6, 1.1):  # a fall: lying down
            x, face, x_you, feet, tall = sv._blocking(shot, action, -1, lt, 2.0, mia, jake if kind == "two" else None)
            figures = [ink(mia, Pose("shocked", action, lt, 2, False, face), x, feet, tall, zoom_y)]
            if kind == "two":
                figures.append(ink(jake, Pose("neutral", "none", lt, 0, False, -1), x_you, feet, tall, zoom_y))  # at her
            cols = [np.flatnonzero(a.any(axis=0)) for a in figures]
            for a, c in zip(figures, cols):
                rows = np.flatnonzero(a.any(axis=1))
                assert 0 < c[0] and c[-1] < sv.W // 2 - 1 and 0 < rows[0] and rows[-1] < sv.H // 2 - 1, (
                    action, kind, zoom, lt, c[[0, -1]], rows[[0, -1]])
            if kind == "two" and action != "fall":  # lying down he may reach her feet
                assert cols[0][-1] < cols[1][0], (action, zoom, lt, cols[0][-1], cols[1][0])
            elif kind == "insert":  # the prop's middle stays clear (a fall lies below it, under the caption)
                assert not figures[0][int(0.15 * sv.H):int(0.3 * sv.H), sv.W // 4 - 10:sv.W // 4 + 10].any(), (
                    action, zoom, lt)


def test_props_drawn_once_named_by_slug():
    job, prompts, orig = Path(tempfile.mkdtemp()), [], pipeline.draw
    pipeline.draw = lambda prompt, ref: prompts.append(prompt) or b"png"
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


def test_missing_location_uses_first_then_backdrop():
    kitchen, yard = Path("kitchen.png"), Path("yard.png")
    images = {"kitchen": kitchen, "yard": yard}
    assert sv.background_for("yard", images) == yard
    assert sv.background_for("attic", images) == kitchen
    assert sv.background_for("attic", {}) is None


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


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
