import json, subprocess, tempfile
from pathlib import Path

import cairo
import numpy as np
import scipy.io.wavfile

import pipeline
import skit as sk
import skit_video as sv

CAST = sk.load_cast(Path(__file__).parent / "channels" / "skits" / "cast.json")


def wav(path: Path, *parts: tuple[float, float], rate: int = 24000) -> Path:
    """parts: (seconds, amplitude) runs of a 220 Hz tone, 0 amplitude for silence; 16-bit mono like Pocket TTS."""
    x = np.concatenate([a * np.sin(2 * np.pi * 220 * np.arange(int(s * rate)) / rate) for s, a in parts])
    scipy.io.wavfile.write(path, rate, (x * 32767).astype(np.int16))
    return path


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


def test_shot_plan():
    skit = {"lines": [line("Ben", "Why is it screaming?", "shocked", "shake"), line("Jake", "Whoa!", do="fall"),
                      line("Mia", "It was me.", "smug", reveal=True)]}
    plan = sv.shot_plan(skit)
    assert plan[0]["kind"] == "close" and plan[0]["who"] == "Ben" and not plan[0]["zoom"]
    assert plan[1]["kind"] == "two" and plan[1]["with"] == "Ben"  # a fall needs the whole body and someone to see it
    assert plan[2]["zoom"] and plan[2]["kind"] == "close"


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
    skit = {"lines": [line("Ben", "Why is the fridge screaming?", "shocked", "shake", sfx="sting"),
                      line("Jake", "It was me all along.", "laughing", "fall", reveal=True),
                      line("Mia", "Subscribe!", "smug", "point")]}
    wavs = [wav(d / f"{n}.wav", (s, 0.4)) for n, s in enumerate((0.9, 1.0, 0.6))]
    video = sv.render_skit(d, skit, CAST, wavs, images={})
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                                       "stream=width,height,r_frame_rate:format=duration", "-of", "json", str(video)],
                                      capture_output=True, text=True, check=True).stdout)
    v = probe["streams"][0]
    assert (v["width"], v["height"], v["r_frame_rate"]) == (1080, 1920, "24/1"), v
    end = sv.spans([sv.line_seconds(w) for w in wavs], freeze_after=1)[-1][1]
    assert abs(float(probe["format"]["duration"]) - end) < 0.1, (probe["format"], end)
    assert abs(pipeline.loudness(video) + 14) < 1
    frame = np.frombuffer(subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(video), "-frames:v", "1", "-f",
                                          "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout,
                          np.uint8).reshape(1920, 1080, 3).astype(int)
    blue = np.array([int(c * 255) for c in CAST["Ben"][0].color])
    assert (np.abs(frame - blue).sum(axis=2) < 60).sum() > 500  # Ben's caption, in his color, from frame 1
    assert not (d / "raw.mp4").exists() and not (d / "mix.wav").exists()


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
