"""Skit voices: one wav per line, lead-in trimmed. SKIT_VOICE_ENGINE (.env) picks the engine: chatterbox (the
default: it acts the face and tone) or pocket. A voice is a reference clip, channels/skits/voices/<name>.wav (from the
repo root); Pocket also takes its built-in names (michael)."""
import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path

import numpy as np
import scipy.io.wavfile

ROOT = Path(__file__).resolve().parent
VOICES_PYTHON = ROOT / ".venv-voices" / "Scripts" / "python.exe"  # Chatterbox's transformers can't share .venv
WORKER = ROOT / "tools" / "voice_worker.py"
FIRST_REPLY, NEXT_REPLY = 300, 120  # seconds to wait for a line: the first includes loading the model (30-75 s)

# Chatterbox's exaggeration (0.5 is its plain read) from the face; each tone then moves it and sets cfg_weight (0.5 is
# Chatterbox's default; its README pairs 0.3 with a high exaggeration for dramatic lines). cfg_weight didn't move the
# pace reliably in a trial, so pace is a tempo, applied with ffmpeg's atempo. Loudness per tone is skit_video.level's.
FACE = {"neutral": 0.5, "angry": 0.7, "shocked": 0.7, "scared": 0.6, "laughing": 0.65, "smug": 0.45}
TONE = {  # tone: (exaggeration change, cfg_weight, tempo)
    "normal": (0.0, 0.5, 1.0),
    "excited": (0.15, 0.3, 1.04),
    "shout": (0.3, 0.3, 1.0),
    "whisper": (-0.25, 0.5, 0.94),  # no real whisper: calm, slow and (in the mix) 6 dB down
    "sarcastic": (-0.1, 0.5, 0.92),
    "nervous": (0.15, 0.5, 1.08),
    "deadpan": (-0.25, 0.5, 0.97),
}


def settings(face: str, tone: str) -> tuple[float, float, float]:
    """(exaggeration, cfg_weight, tempo) for a line; an unknown face reads neutral, an unknown tone normal."""
    change, cfg, tempo = TONE.get(tone, TONE["normal"])
    return round(min(1.0, max(0.25, FACE.get(face, 0.5) + change)), 2), cfg, tempo


def _clip(voice: str) -> str:
    """A reference clip's full path; anything else (a Pocket voice name) as it is."""
    return str(ROOT / voice) if voice.endswith(".wav") else voice


class PocketEngine:
    """Pocket TTS: the model loads on first use, then one state per voice is cached. Face and tone are ignored."""
    name = "pocket"  # as in ENGINES, recorded with the lines it voices (runner._voice_lines) for the post's credits

    def __init__(self):
        self.model, self.states = None, {}

    def generate(self, text: str, voice: str, face: str, tone: str = "normal") -> tuple[int, np.ndarray]:
        if self.model is None:
            from pocket_tts import TTSModel
            self.model = TTSModel.load_model()
        if voice not in self.states:
            self.states[voice] = self.model.get_state_for_audio_prompt(_clip(voice))
        audio = self.model.generate_audio(self.states[voice], text)
        if audio.is_floating_point():
            audio = (audio.clamp(-1, 1) * 32767).short()  # 16-bit PCM so stdlib wave can read it
        return self.model.sample_rate, audio.numpy()


class ChatterboxEngine:
    """Chatterbox, cloning the voice's clip, through tools/voice_worker.py in .venv-voices: started on the first line
    and kept for the next (the model loads once, 30 to 75 s); a worker that stopped (idle 2 minutes, or crashed)
    is started again."""
    name = "chatterbox"

    def __init__(self):
        self.proc = None

    def generate(self, text: str, voice: str, face: str, tone: str = "normal") -> tuple[int, np.ndarray]:
        exaggeration, cfg_weight, _ = settings(face, tone)
        out = Path(tempfile.gettempdir()) / f"chatterbox-{os.getpid()}.wav"
        ask = json.dumps({"text": text, "prompt": _clip(voice), "exaggeration": exaggeration,
                          "cfg_weight": cfg_weight, "out": str(out)}) + "\n"
        reply = self._ask(ask) or self._ask(ask)  # a stopped worker gets one fresh start
        if "ok" not in reply:
            raise RuntimeError(f"Chatterbox: {reply.get('error', 'the voice worker stopped')}")
        rate, samples = scipy.io.wavfile.read(out)
        out.unlink()
        return rate, samples

    def _ask(self, ask: str) -> dict:
        """The worker's reply to one request line; {} when it stopped (then it is cleared for a new one). A worker
        that doesn't answer in time (FIRST_REPLY with the model load, else NEXT_REPLY) is killed and the line fails:
        a hung one would otherwise hold the graphics card and every video's drawing turn until a restart."""
        fresh = self.proc is None or self.proc.poll() is not None
        if fresh:
            self.proc = subprocess.Popen([str(VOICES_PYTHON), str(WORKER)], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, text=True,
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        line: list[str] = []
        try:
            self.proc.stdin.write(ask)
            self.proc.stdin.flush()
            reader = threading.Thread(target=lambda: line.append(self.proc.stdout.readline()), daemon=True)
            reader.start()
            reader.join(FIRST_REPLY if fresh else NEXT_REPLY)
            if reader.is_alive():
                self.close()
                raise RuntimeError(f"the voice worker stopped answering for "
                                   f"{FIRST_REPLY if fresh else NEXT_REPLY:.0f} s, so it was stopped; press Retry")
            reply = json.loads(line[0] or "{}")
        except (OSError, ValueError):
            reply = {}
        if not reply:
            self.close()
        return reply

    def close(self) -> None:
        """Stops the worker, freeing the graphics card (for local images); the next line starts it again."""
        if self.proc:
            self.proc.kill()
            self.proc.wait()
            self.proc = None


ENGINES = {"chatterbox": ChatterboxEngine, "pocket": PocketEngine}
ENGINE = None  # picked on the first line (after .env loads), unless set already
_POCKET = None  # Pocket for the voices Chatterbox can't clone, made on the first one
# ponytail: one line at a time across all callers (one model, one graphics card)
_lock = threading.Lock()


def engine(voice: str = ""):
    """The engine that voices `voice`: SKIT_VOICE_ENGINE's, but Chatterbox clones only from a .wav clip, so any other
    voice (a Pocket built-in name or export, as Lantern's narrator VOICE_FILE) is always Pocket's."""
    global ENGINE, _POCKET
    if ENGINE is None:
        name = os.environ.get("SKIT_VOICE_ENGINE", "").strip().lower() or "chatterbox"
        if name not in ENGINES:
            raise ValueError(f"SKIT_VOICE_ENGINE={name!r}: use one of {', '.join(ENGINES)}")
        ENGINE = ENGINES[name]()
    if voice and not voice.endswith(".wav") and isinstance(ENGINE, ChatterboxEngine):
        _POCKET = _POCKET or PocketEngine()
        return _POCKET
    return ENGINE


def release() -> None:
    """After a skit's lines: stops the voice worker so the graphics card is free for drawing; the next line starts it
    again."""
    with _lock:
        if ENGINE is not None and hasattr(ENGINE, "close"):
            ENGINE.close()


def _tempo(rate: int, samples: np.ndarray, tempo: float) -> np.ndarray:
    if tempo == 1:
        return samples
    pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "s16le", "-ar", str(rate), "-ac", "1", "-i", "-",
                          "-filter:a", f"atempo={tempo}", "-f", "s16le", "-"],
                         input=samples.astype("<i2").tobytes(), capture_output=True, check=True).stdout
    return np.frombuffer(pcm, "<i2")


def speak(text: str, voice: str, face: str, out: Path, tone: str = "normal") -> Path:
    """Writes a 16-bit mono wav through a temp file, at the tone's tempo, with the lead-in cut to 0.05 s; returns
    out."""
    with _lock:
        rate, samples = engine(voice).generate(text, voice, face, tone)
        samples = _tempo(rate, samples, settings(face, tone)[2])
        # same rule as pipeline.narrate, copied because pipeline.py is shared
        loud = np.flatnonzero(np.abs(samples.astype(np.int32)) > 1000)
        samples = samples[max(0, loud[0] - rate // 20):] if loud.size else samples
        tmp = out.with_suffix(".tmp.wav")
        scipy.io.wavfile.write(tmp, rate, samples)
        tmp.replace(out)
    return out
