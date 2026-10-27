"""Original sound effects for the Roommate Wars skits, synthesized in code: nothing downloaded, nothing to license.
Interface pinned first (docs/superpowers/plans/2026-10-27-roommate-wars.md, Task 5); the sounds come with Task 5."""
import numpy as np
from scipy.signal import butter, sosfilt

from pipeline import whoosh

NAMES = ("whoosh", "bonk", "splash", "pop", "crash", "sting", "boing")
EDGE = 0.005  # seconds of silence, then a fade of the same length, at the start; a fade at the end


def _time(seconds: float, rate: int) -> np.ndarray:
    return np.arange(int(seconds * rate)) / rate


def _tone(freq: np.ndarray, rate: int, harmonic: int = 1) -> np.ndarray:
    """Sine following a per-sample frequency in Hz."""
    return np.sin(2 * np.pi * harmonic * np.cumsum(freq) / rate)


def _noise(n: int, rate: int, lo: float, hi: float, seed: int) -> np.ndarray:
    sos = butter(2, [lo, min(hi, 0.45 * rate)], "bandpass", fs=rate, output="sos")
    return sosfilt(sos, np.random.default_rng(seed).standard_normal(n))


def _bonk(rate: int) -> np.ndarray:
    """Cartoon head bonk: a low falling thump, a hollow knock (what a phone speaker hears) and a click."""
    t = _time(0.35, rate)
    thump = _tone(90 + 120 * np.exp(-t / 0.03), rate) * np.exp(-t / 0.07)
    knock = _tone(560 - 120 * t, rate) * np.exp(-t / 0.035)
    click = _noise(len(t), rate, 2000, 9000, 1) * np.exp(-t / 0.003)
    return thump + 0.8 * knock + 0.15 * click


def _splash(rate: int) -> np.ndarray:
    """A burst of band-passed noise, swelling in over 20 ms, with a few rising droplet blips in its tail."""
    t = _time(0.7, rate)
    x = _noise(len(t), rate, 700, 6000, 2) * (1 - np.exp(-t / 0.02)) * np.exp(-t / 0.15)
    x /= np.abs(x).max()
    rng, d = np.random.default_rng(3), _time(0.04, rate)
    drop = _tone(900 + 1200 * d / d[-1], rate) * np.sin(np.pi * d / d[-1])
    for s in rng.uniform(0.12, 0.45, 5):
        i = int(s * rate)
        x[i:i + len(d)] += rng.uniform(0.2, 0.4) * drop[:len(x) - i]
    return x


def _pop(rate: int) -> np.ndarray:
    """Cork pop: a noise burst under a tone dropping from 1.1 kHz to 300 Hz."""
    t = _time(0.18, rate)
    return (_tone(300 + 800 * np.exp(-t / 0.012), rate) * np.exp(-t / 0.03)
            + 0.4 * _noise(len(t), rate, 1000, 8000, 4) * np.exp(-t / 0.004))


def _crash(rate: int) -> np.ndarray:
    """Things knocked over: a noisy smash with a long bright decay, then a few falling bits."""
    t = _time(0.9, rate)
    x = (_noise(len(t), rate, 1000, 8000, 5) * np.exp(-t / 0.16)
         + 1.5 * _noise(len(t), rate, 80, 500, 6) * np.exp(-t / 0.06))
    x /= np.abs(x).max()
    rng = np.random.default_rng(7)
    for s in rng.uniform(0.08, 0.45, 6):
        i = int(s * rate)
        bit = _noise(len(t) - i, rate, 2000, 7000, i) * np.exp(-t[:len(t) - i] / 0.025)
        x[i:] += rng.uniform(0.15, 0.35) * bit / np.abs(bit).max()
    return x


def _sting(rate: int) -> np.ndarray:
    """Short brassy major-chord stab (C major, C4 to C5), detuned saw-like voices."""
    t = _time(0.8, rate)
    x = sum(_tone(np.full(len(t), 440 * 2 ** ((m - 69) / 12) * 2 ** (c / 1200)), rate, k) / k
            for m in (60, 64, 67, 72) for c in (-7, 7) for k in range(1, 8))
    return x * (0.6 * np.exp(-t / 0.07) + 0.4 * np.exp(-t / 0.2))


def _boing(rate: int) -> np.ndarray:
    """Spring boing: a sine (plus a little octave) whose pitch wobbles at 11 Hz while falling from 330 to 250 Hz."""
    t = _time(0.75, rate)
    f = (330 - 110 * t) * (1 + 0.3 * np.exp(-t / 0.3) * np.sin(2 * np.pi * 11 * t))
    return (_tone(f, rate) + 0.3 * _tone(f, rate, 2)) * np.exp(-t / 0.17)


MAKERS = {"bonk": _bonk, "splash": _splash, "pop": _pop, "crash": _crash, "sting": _sting, "boing": _boing}
# peaks set so each is about equally loud on a phone speaker (RMS above 250 Hz, loudest 100 ms)
PEAKS = {"whoosh": 0.35, "bonk": 0.5, "splash": 0.33, "pop": 0.33, "crash": 0.33, "sting": 0.42, "boing": 0.2}


def sound(name: str, rate: int = 44100) -> np.ndarray:
    """One effect as float32 mono at `rate`, 0.15-1.0 s, its peak at PEAKS[name]: 5 ms of silence, a 5 ms fade in,
    the sound, a 5 ms fade out. An unknown name gives an empty array."""
    if name not in NAMES:
        return np.zeros(0, np.float32)
    x = whoosh(rate) if name == "whoosh" else MAKERS[name](rate)
    e = int(EDGE * rate)
    ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(e) / e)
    x[:e] *= ramp
    x[-e:] *= ramp[::-1]
    return np.concatenate([np.zeros(e), PEAKS[name] * x / np.abs(x).max()]).astype(np.float32)
