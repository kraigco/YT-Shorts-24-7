"""voices.speak with a fake engine: no real TTS model is loaded."""
import tempfile
import wave
from pathlib import Path

import numpy as np

import voices

RATE = 24000


class Fake:
    def __init__(self):
        self.calls = []

    def generate(self, text, voice, face):
        self.calls.append((text, voice, face))
        t = np.arange(RATE) / RATE
        tone = (np.sin(2 * np.pi * 440 * t) * 10000).astype(np.int16)
        return RATE, np.concatenate([np.zeros(RATE // 2, np.int16), tone])  # 0.5 s silence, then 1 s tone


def read(path):
    with wave.open(str(path)) as w:
        assert w.getnchannels() == 1 and w.getsampwidth() == 2 and w.getframerate() == RATE
        return np.frombuffer(w.readframes(w.getnframes()), np.int16)


def test_speak_trims_lead_in():
    voices.ENGINE = Fake()
    out = Path(tempfile.mkdtemp()) / "line.wav"
    samples = read(voices.speak("Hi.", "michael", "shocked", out))
    first_loud = np.flatnonzero(np.abs(samples.astype(np.int32)) > 1000)[0]
    assert first_loud <= 0.06 * RATE, first_loud / RATE
    assert len(samples) >= RATE  # the tone itself is all kept


def test_speak_writes_atomically():
    voices.ENGINE = Fake()
    folder = Path(tempfile.mkdtemp())
    out = folder / "01.wav"
    assert voices.speak("Hi.", "eve", "smug", out) == out
    assert [p.name for p in folder.iterdir()] == ["01.wav"]  # no .tmp.wav left behind
    read(out)


def test_speak_passes_voice_and_face():
    fake = voices.ENGINE = Fake()
    voices.speak("Open it.", "marius", "angry", Path(tempfile.mkdtemp()) / "a.wav")
    assert fake.calls == [("Open it.", "marius", "angry")]


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
