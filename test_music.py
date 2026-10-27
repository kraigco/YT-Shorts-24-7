import tempfile
from functools import cache
from pathlib import Path

import numpy as np

from tools.music import MOODS, SR, main, render

SECONDS = 12.0


@cache
def track(mood: str, seed: int = 1) -> np.ndarray:
    return render(mood, seed, SECONDS)


def test_every_mood_renders_a_clean_track():
    for mood in MOODS:
        a = track(mood)
        assert len(a) == int(SECONDS * SR), mood
        assert np.isfinite(a).all(), mood
        assert np.abs(a).max() <= 0.9, mood
        assert np.sqrt(np.mean(a ** 2)) > 0.03, mood  # not silent


def test_fades_in_and_out():
    for mood in MOODS:
        a = track(mood)
        assert np.abs(a[:SR // 10]).max() < 0.02 and np.abs(a[-SR // 10:]).max() < 0.02, mood
        assert np.abs(a[:SR // 10]).max() < np.abs(a[3 * SR:5 * SR]).max() / 10, mood


def test_seeds_make_different_tracks():
    for mood in MOODS:
        assert abs(np.corrcoef(track(mood, 1), track(mood, 2))[0, 1]) < 0.5, mood
    assert (render("eerie", 3, 2.0) == render("eerie", 3, 2.0)).all()  # same seed, same track


def test_unknown_mood_raises():
    try:
        render("cozy")
        assert False
    except ValueError:
        pass


def test_comedy_is_appended_last():
    assert MOODS == ("eerie", "mystery", "tense", "sad", "wonder", "comedy")  # older moods keep their seeds
    assert np.sqrt(np.mean(render("comedy", 1, 10) ** 2)) > 0.03


def test_cli_mood_option_makes_only_that_mood():
    with tempfile.TemporaryDirectory() as d:
        assert main(["--mood", "comedy", "--count", "2", "--seconds", "3", "--out", d]) == 0
        assert sorted(p.name for p in Path(d).iterdir()) == ["comedy_01.mp3", "comedy_02.mp3"]


def test_cli_writes_mp3_per_mood():
    with tempfile.TemporaryDirectory() as d:
        assert main(["--count", "1", "--seconds", "4", "--out", d]) == 0
        for mood in MOODS:
            assert (Path(d) / f"{mood}_01.mp3").stat().st_size > 1000, mood
        assert not list(Path(d).glob("*.wav"))


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
