"""Original cozy 8-bit background music. Each seed composes a new melody; you own the output.

Usage: python tools/chiptune.py mpt_home/storage/bgm/town_01.mp3 [--seed 1] [--bpm 96] [--sections 4]
"""
import argparse
import random
import subprocess
import sys
from pathlib import Path

import numpy as np
import scipy.io.wavfile
from scipy.signal import lfilter

SR = 44100
SCALE = [0, 2, 4, 5, 7, 9, 11]  # major scale, in semitones
TONIC = 67  # G4
PROGRESSIONS = {"A": [0, 4, 5, 3], "B": [3, 0, 1, 4]}  # scale-degree chord roots: I V vi IV / IV I ii V
RHYTHMS = [[2, 2, 2, 2], [1, 1, 2, 2, 2], [3, 1, 2, 2], [2, 1, 1, 2, 2], [4, 2, 2]]  # eighth notes per bar
CADENCE = [2, 2, 4]


def midi(step: int, base: int = TONIC) -> int:
    octave, degree = divmod(step, 7)
    return base + 12 * octave + SCALE[degree]


def tone(freq: float, seconds: float, kind: str, vibrato: bool = False) -> np.ndarray:
    n = int(seconds * SR)
    t = np.arange(n) / SR
    f = freq * (1 + (0.004 * np.sin(2 * np.pi * 5.5 * t) * (t > 0.15) if vibrato else 0))
    phase = np.cumsum(f) / SR % 1
    wave = {"pulse": np.where(phase < 0.25, 1.0, -1.0),
            "square": np.where(phase < 0.125, 1.0, -1.0),
            "triangle": 2 * np.abs(2 * phase - 1) - 1}[kind]
    env = np.minimum(1, t / 0.005) * (0.7 + 0.3 * np.exp(-t / 0.05))
    env *= np.clip((seconds - t) / 0.03, 0, 1)  # release, avoids clicks
    return wave * env


def melody(rng: random.Random, chords: list[int]) -> list[tuple[int | None, int]]:
    """(scale step or None for rest, length in eighths) for each note; phrase ends on the tonic."""
    notes, step = [], 4
    for bar, root in enumerate(chords):
        last = bar == len(chords) - 1
        for i, eighths in enumerate(CADENCE if last else rng.choice(RHYTHMS)):
            if last and i == 2:
                step = 7 if step > 3 else 0
            elif i == 0:  # strong beat: nearest chord tone
                step = min((root + k + 7 * o for k in (0, 2, 4) for o in (0, 1)), key=lambda s: abs(s - step))
            else:
                step = max(0, min(10, step + rng.choice([-2, -1, -1, 1, 1, 2])))
            notes.append((None if not last and rng.random() < 0.08 else step, eighths))
    return notes


def render(seed: int = 1, bpm: int = 96, sections: int = 4) -> np.ndarray:
    rng = random.Random(seed)
    beat = 60 / bpm
    themes = {name: melody(rng, chords * 2) for name, chords in PROGRESSIONS.items()}
    plan = ["A", "B"] * (sections // 2) + ["A"] * (sections % 2)
    out = np.zeros(int(len(plan) * 8 * 4 * beat * SR) + SR)

    def add(start: float, wave: np.ndarray, gain: float) -> None:
        i = int(start * SR)
        out[i:i + len(wave)] += gain * wave[:len(out) - i]

    t = 0.0
    for name in plan:
        for step, eighths in themes[name]:
            if step is not None:
                add(t, tone(440 * 2 ** ((midi(step) - 69) / 12), eighths * beat / 2, "pulse", vibrato=True), 0.22)
            t += eighths * beat / 2
        for bar, root in enumerate(PROGRESSIONS[name] * 2):
            bar_start = t - (8 - bar) * 4 * beat
            for k in range(16):  # sixteenth-note arpeggio on the chord
                note = midi(root + (0, 2, 4, 2)[k % 4], TONIC - 12)
                add(bar_start + k * beat / 4, tone(440 * 2 ** ((note - 69) / 12), beat / 4, "square"), 0.07)
            for b in (0, 2):  # bass on beats 1 and 3
                note = midi(root + (0 if b == 0 else 4), TONIC - 24)
                add(bar_start + b * beat, tone(440 * 2 ** ((note - 69) / 12), 2 * beat, "triangle"), 0.28)
            for b in range(4):  # soft off-beat hi-hat
                hat = np.random.default_rng(seed * 1000 + bar * 4 + b).uniform(-1, 1, int(0.03 * SR))
                add(bar_start + (b + 0.5) * beat, hat * np.exp(-np.arange(len(hat)) / (0.008 * SR)), 0.04)
    out = out[:int(t * SR)]
    out = lfilter([0.35], [1, -0.65], out)  # gentle low-pass to soften square edges
    return out / np.abs(out).max() * 0.8


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path, help=".wav or .mp3")
    parser.add_argument("--seed", type=int, default=1, help="each seed composes a different melody")
    parser.add_argument("--bpm", type=int, default=96)
    parser.add_argument("--sections", type=int, default=4, help="8-bar sections, alternating A/B")
    args = parser.parse_args(argv)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    wav = args.out.with_suffix(".wav")
    scipy.io.wavfile.write(wav, SR, (render(args.seed, args.bpm, args.sections) * 32767).astype(np.int16))
    if args.out.suffix.lower() == ".mp3":
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(wav), "-b:a", "192k", str(args.out)], check=True)
        wav.unlink()
    print(args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
