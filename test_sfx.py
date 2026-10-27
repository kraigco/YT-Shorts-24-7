import numpy as np

from sfx import NAMES, sound

RATE = 44100
EDGE = int(0.005 * RATE)  # 5 ms


def test_each_sound_is_short_soft_and_clickless():
    for name in NAMES:
        a = sound(name)
        assert a.dtype == np.float32 and a.ndim == 1, name
        assert 0.15 <= len(a) / RATE <= 1.0, name
        assert 0.05 < np.abs(a).max() <= 0.5, name
        assert np.abs(a[:EDGE]).max() < 0.01 and np.abs(a[-EDGE:]).max() < 0.01, name


def test_sounds_differ():
    for i, x in enumerate(NAMES):
        for y in NAMES[i + 1:]:
            a, b = sound(x), sound(y)
            n = min(len(a), len(b))
            assert abs(np.corrcoef(a[:n], b[:n])[0, 1]) < 0.9, (x, y)


def test_unknown_sound_is_empty():
    assert len(sound("kazoo")) == 0


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
