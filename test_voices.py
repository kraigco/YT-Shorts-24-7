"""voices.speak with a fake engine, and the Chatterbox engine with a fake chatterbox: no real TTS model is loaded."""
import contextlib
import json
import os
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

import skit
import voices

RATE = 24000


class Fake:
    def __init__(self):
        self.calls = []

    def generate(self, text, voice, face, tone="normal"):
        self.calls.append((text, voice, face, tone))
        t = np.arange(RATE) / RATE
        beep = (np.sin(2 * np.pi * 440 * t) * 10000).astype(np.int16)
        return RATE, np.concatenate([np.zeros(RATE // 2, np.int16), beep])  # 0.5 s silence, then 1 s tone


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
    assert fake.calls == [("Open it.", "marius", "angry", "normal")]


def test_speak_passes_tone():
    fake = voices.ENGINE = Fake()
    voices.speak("Open it.", "marius", "angry", Path(tempfile.mkdtemp()) / "a.wav", tone="whisper")
    assert fake.calls == [("Open it.", "marius", "angry", "whisper")]


def test_engine_selected_by_env():
    old = os.environ.get("SKIT_VOICE_ENGINE")
    try:
        voices.ENGINES["fake"] = Fake
        os.environ["SKIT_VOICE_ENGINE"] = "fake"
        voices.ENGINE = None
        voices.speak("Hi.", "eve", "smug", Path(tempfile.mkdtemp()) / "a.wav")
        assert isinstance(voices.ENGINE, Fake) and voices.ENGINE.calls == [("Hi.", "eve", "smug", "normal")]
        del os.environ["SKIT_VOICE_ENGINE"]
        voices.ENGINE = None
        assert isinstance(voices.engine(), voices.ChatterboxEngine)  # the default; its worker starts on the first line
        os.environ["SKIT_VOICE_ENGINE"] = "Pocket"
        voices.ENGINE = None
        assert isinstance(voices.engine(), voices.PocketEngine)
        os.environ["SKIT_VOICE_ENGINE"] = "nope"
        voices.ENGINE = None
        try:
            voices.engine()
            assert False
        except ValueError as e:
            assert "nope" in str(e) and "chatterbox" in str(e)
    finally:
        voices.ENGINES.pop("fake", None)
        voices.ENGINE = None
        if old is None:
            os.environ.pop("SKIT_VOICE_ENGINE", None)
        else:
            os.environ["SKIT_VOICE_ENGINE"] = old


def test_chatterbox_hands_pocket_voices_to_pocket():
    # Chatterbox clones only from a .wav clip: Lantern's narrator (VOICE_FILE, a Pocket built-in name like
    # bill_boerst or an exported voice) is always voiced by Pocket, whatever SKIT_VOICE_ENGINE says.
    old = voices.ENGINE, voices._POCKET
    try:
        voices.ENGINE, voices._POCKET = voices.ChatterboxEngine(), Fake()  # no worker starts: none is asked
        assert voices.engine("channels/skits/voices/jake.wav") is voices.ENGINE and voices.engine() is voices.ENGINE
        assert voices.engine("bill_boerst") is voices._POCKET and voices.engine("voice/me.safetensors") is voices._POCKET
        out = Path(tempfile.mkdtemp()) / "01.wav"
        voices.speak("You lift the lantern.", "bill_boerst", "scared", out)
        assert voices._POCKET.calls == [("You lift the lantern.", "bill_boerst", "scared", "normal")] and out.exists()
        voices.ENGINE = fake = Fake()  # any other engine takes every voice, as before
        assert voices.engine("bill_boerst") is fake
    finally:
        voices.ENGINE, voices._POCKET = old


def test_settings_follow_face_and_tone():
    assert set(voices.TONE) == set(skit.TONES)
    for face in ("neutral", "angry", "shocked", "laughing", "smug", "scared"):
        for tone in skit.TONES:
            exaggeration, cfg, tempo = voices.settings(face, tone)
            assert 0.25 <= exaggeration <= 1 and 0 < cfg <= 1 and 0.8 < tempo < 1.2, (face, tone)
    ex = {tone: voices.settings("neutral", tone)[0] for tone in skit.TONES}
    assert ex["shout"] > ex["excited"] > ex["normal"] > ex["deadpan"] and ex["whisper"] < ex["normal"]
    assert ex["nervous"] > ex["normal"]
    assert voices.settings("angry", "normal")[0] > voices.settings("smug", "normal")[0]
    assert voices.settings("x", "y") == voices.settings("neutral", "normal")  # unknown face and tone
    assert voices.settings("neutral", "sarcastic")[2] < 1 < voices.settings("neutral", "nervous")[2]


def test_tone_sets_tempo():
    folder = Path(tempfile.mkdtemp())
    lengths = {}
    for tone in ("normal", "nervous", "sarcastic"):
        voices.ENGINE = Fake()
        lengths[tone] = len(read(voices.speak("Hi.", "eve", "smug", folder / f"{tone}.wav", tone=tone)))
    for tone in ("nervous", "sarcastic"):
        want = lengths["normal"] / voices.settings("smug", tone)[2]
        assert abs(lengths[tone] - want) < 0.02 * want, (tone, lengths)


FAKE_CHATTERBOX = '''
import json, os, torch
LOG = os.path.join(os.path.dirname(__file__), "..", "calls.jsonl")

def log(**kw):
    with open(LOG, "a") as f:
        f.write(json.dumps(kw) + "\\n")

class ChatterboxTTS:
    sr = 24000

    @classmethod
    def from_pretrained(cls, device):
        log(load=device)
        print("library chatter on stdout")  # must not break the answers
        return cls()

    def generate(self, text, audio_prompt_path=None, exaggeration=0.5, cfg_weight=0.5):
        log(text=text, prompt=audio_prompt_path, exaggeration=exaggeration, cfg_weight=cfg_weight)
        if text == "die":
            os._exit(3)
        if text == "bad":
            raise ValueError("bad text")
        return 0.5 * torch.sin(torch.arange(12000) / 10).unsqueeze(0)
'''


@contextlib.contextmanager
def fake_worker(**env):
    """The real tools/voice_worker.py, run by this python with a fake chatterbox package in front; yields the engine
    and a reader of the fake's calls."""
    fake = Path(tempfile.mkdtemp())
    (fake / "chatterbox").mkdir()
    (fake / "chatterbox" / "__init__.py").write_text("")
    (fake / "chatterbox" / "tts.py").write_text(FAKE_CHATTERBOX)
    env["PYTHONPATH"] = str(fake)
    old_python, old_env = voices.VOICES_PYTHON, {k: os.environ.get(k) for k in env}
    voices.VOICES_PYTHON = Path(sys.executable)
    os.environ.update(env)
    engine = voices.ChatterboxEngine()
    try:
        yield engine, lambda: [json.loads(x) for x in (fake / "calls.jsonl").read_text().splitlines()]
    finally:
        engine.close()
        voices.VOICES_PYTHON = old_python
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_chatterbox_engine_runs_one_worker():
    jake = "channels/skits/voices/jake.wav"
    with fake_worker() as (engine, calls):
        rate, samples = engine.generate("Hi.", jake, "angry", "shout")
        assert rate == 24000 and samples.dtype == np.int16 and len(samples) == 12000 and samples.max() > 10000
        engine.generate("Bye.", "channels/skits/voices/mia.wav", "smug", "deadpan")
        loads, first, second = calls()
        assert list(loads) == ["load"]  # one model load for both lines
        assert first["prompt"] == str(voices.ROOT / "channels" / "skits" / "voices" / "jake.wav")
        assert (first["exaggeration"], first["cfg_weight"]) == voices.settings("angry", "shout")[:2]
        assert (second["exaggeration"], second["cfg_weight"]) == voices.settings("smug", "deadpan")[:2]
        for text, words in (("bad", "bad text"), ("die", "stopped")):
            try:
                engine.generate(text, jake, "neutral", "normal")
                assert False, text
            except RuntimeError as e:
                assert words in str(e), e
        assert [c["text"] for c in calls() if "text" in c][-2:] == ["die", "die"]  # one fresh start, then it gives up
        assert engine.generate("Back.", jake, "neutral", "normal")[1].size == 12000  # a new worker
        assert len([c for c in calls() if "load" in c]) == 3


def test_hung_worker_times_out_and_is_stopped():
    # A worker that never answers (a stalled model download, a driver hang) must not hold the graphics card and every
    # other video's drawing turn forever: the line fails after the wait, the worker is killed, a Retry starts afresh.
    hang = Path(tempfile.mkdtemp()) / "hang.py"
    hang.write_text("import sys, time\nsys.stdin.readline()\ntime.sleep(60)\n", encoding="utf-8")
    orig = (voices.VOICES_PYTHON, voices.WORKER, voices.FIRST_REPLY, voices.NEXT_REPLY)
    voices.VOICES_PYTHON, voices.WORKER, voices.FIRST_REPLY, voices.NEXT_REPLY = Path(sys.executable), hang, 0.5, 0.5
    engine = voices.ChatterboxEngine()
    try:
        start = time.monotonic()
        try:
            engine.generate("Hello.", "channels/skits/voices/jake.wav", "neutral", "normal")
            raise AssertionError("a hung worker must fail the line")
        except RuntimeError as e:
            assert "stopped answering" in str(e), e
        assert time.monotonic() - start < 5 and engine.proc is None
    finally:
        engine.close()
        voices.VOICES_PYTHON, voices.WORKER, voices.FIRST_REPLY, voices.NEXT_REPLY = orig


def test_idle_worker_exits_and_comes_back():
    # An idle worker gives the graphics card back (local images need it); the next line starts a new one.
    jake = "channels/skits/voices/jake.wav"
    with fake_worker(VOICE_WORKER_IDLE="1") as (engine, calls):
        engine.generate("Hi.", jake, "neutral")
        for _ in range(100):
            if engine.proc.poll() is not None:
                break
            time.sleep(0.1)
        assert engine.proc.poll() is not None
        assert engine.generate("Again.", jake, "neutral")[1].size == 12000
        assert len([c for c in calls() if "load" in c]) == 2


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
