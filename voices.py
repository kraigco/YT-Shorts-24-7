"""Skit voices: one wav per line, lead-in trimmed. The engine is swappable (Task 7 picks the final one)."""
import threading
from pathlib import Path

import numpy as np
import scipy.io.wavfile


class PocketEngine:
    """Pocket TTS: the model loads on first use, then one state per voice is cached. Face is ignored."""

    def __init__(self):
        self.model, self.states = None, {}

    def generate(self, text: str, voice: str, face: str) -> tuple[int, np.ndarray]:
        if self.model is None:
            from pocket_tts import TTSModel
            self.model = TTSModel.load_model()
        if voice not in self.states:
            self.states[voice] = self.model.get_state_for_audio_prompt(voice)
        audio = self.model.generate_audio(self.states[voice], text)
        if audio.is_floating_point():
            audio = (audio.clamp(-1, 1) * 32767).short()  # 16-bit PCM so stdlib wave can read it
        return self.model.sample_rate, audio.numpy()


ENGINE = PocketEngine()
# ponytail: one line at a time across all callers (the CPU is the limit anyway)
_lock = threading.Lock()


def speak(text: str, voice: str, face: str, out: Path) -> Path:
    """Writes a 16-bit mono wav through a temp file, with the lead-in cut to 0.05 s; returns out."""
    with _lock:
        rate, samples = ENGINE.generate(text, voice, face)
        # same rule as pipeline.narrate, copied because pipeline.py is shared
        loud = np.flatnonzero(np.abs(samples.astype(np.int32)) > 1000)
        samples = samples[max(0, loud[0] - rate // 20):] if loud.size else samples
        tmp = out.with_suffix(".tmp.wav")
        scipy.io.wavfile.write(tmp, rate, samples)
        tmp.replace(out)
    return out
