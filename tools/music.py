"""Original ambient background music for story narration, one mood per story. Every note is synthesized from a seed,
nothing is sampled, so Content ID has nothing to match and you own the output.

Usage: python tools/music.py [--mood comedy] [--count 4] [--seconds 75] [--out mpt_home/storage/bgm]
Writes <out>/<mood>_<NN>.mp3 for every mood in MOODS (or just --mood), using seed NN.
"""
import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np
import scipy.io.wavfile
from scipy.signal import butter, fftconvolve, lfilter, sosfilt, sosfiltfilt

SR = 44100
MOODS = ("eerie", "mystery", "tense", "sad", "wonder", "comedy")  # append new moods: the index seeds each mood
MINOR = (0, 2, 3, 5, 7, 8, 10)
MAJOR = (0, 2, 4, 5, 7, 9, 11)
LYDIAN = (0, 2, 4, 6, 7, 9, 11)
MINOR_PROGS = ((0, 5, 2, 6), (0, 3, 5, 4), (0, 6, 5, 6), (0, 5, 3, 4), (0, 2, 6, 3))  # i-VI-III-VII, i-iv-VI-v, ...
BRIGHT_PROGS = ((0, 1, 3, 0), (0, 4, 5, 3), (0, 2, 3, 0), (3, 0, 4, 5), (0, 5, 3, 4))  # I-II-IV-I, I-V-vi-IV, ...
CLUSTERS = ((0, 1, 6), (0, 6, 7), (0, 1, 7), (-1, 0, 6), (0, 6, 13))  # minor 2nds and tritones over the drone
BELL_NOTES = (0, 1, 3, 5, 6, 7, 8)  # minor with a flat 2nd and a tritone
ARPS = ((0, 1, 2, 3), (0, 1, 2, 1), (0, 2, 1, 3), (3, 2, 1, 0), (0, 2, 3, 1))  # orders through the chord tones
OSTINATI = ((0,) * 8, (0, 0, 12, 0, 0, 0, 12, 0), (0, 0, 0, 1, 0, 0, 0, 1), (0, 0, 7, 0, 0, 6, 0, 0))  # eighths
MOVES = ((0, 0, 1, 0), (0, -1, 0, 1), (0, 3, 1, 0), (0, 0, -2, -1))  # ostinato root per 4-bar phrase
CREEPS = ((0, 7), (0, 6), (0, 3))  # intervals in the endlessly rising pad
PENTA = (0, 3, 5, 7, 10, 12, 15, 17, 19)  # minor pentatonic over 1.5 octaves
MAJOR_PENTA = (0, 2, 4, 7, 9, 12, 14, 16, 19)
BASSLINES = ((0, 7, 0, 7), (0, 7, 12, 7), (0, 4, 7, 4), (0, 12, 7, 12))  # staccato bass per bar, over the root
TN = 1 << 14  # wavetable length


def _table(*amps: float) -> np.ndarray:
    ph = 2 * np.pi * np.arange(TN) / TN
    w = sum(a * np.sin((k + 1) * ph) for k, a in enumerate(amps))
    return w / np.abs(w).max()


SINE = _table(1)
SOFT = _table(1, .5, .25, .12, .06)  # warm: pads, drones, plucks
BRIGHT = _table(1, .7, .45, .3, .2, .12, .08, .05)  # piano hammer
GLASS = _table(1, 0, .12, 0, .04)  # celesta-like shimmer


def hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def osc(freq, n: int, table: np.ndarray = SINE, phase: float = 0.0) -> np.ndarray:
    """Wavetable oscillator; freq in Hz, a number or one value per sample (glides)."""
    pos = (np.cumsum(freq) if np.ndim(freq) else np.arange(n) * float(freq)) * (TN / SR) + phase * TN
    return table[pos.astype(np.int64) & (TN - 1)]


def env(n: int, attack: float, release: float, decay: float | None = None) -> np.ndarray:
    """Click-free envelope: raised-cosine attack and release (seconds), optional exponential decay."""
    e = np.ones(n)
    a, r = min(int(attack * SR), n), min(int(release * SR), n)
    if a:
        e[:a] = 0.5 - 0.5 * np.cos(np.pi * np.arange(a) / a)
    if r:
        e[n - r:] *= 0.5 + 0.5 * np.cos(np.pi * np.arange(1, r + 1) / r)
    if decay:
        e *= np.exp(-np.arange(n) / (decay * SR))
    return e


def lfo(n: int, rate: float, rng) -> np.ndarray:
    """Slow 0..1 sine with a random phase."""
    return 0.5 + 0.5 * np.sin(2 * np.pi * rate * np.arange(n) / SR + rng.uniform(0, 2 * np.pi))


def lp(x: np.ndarray, cutoff: float) -> np.ndarray:
    return sosfilt(butter(2, cutoff, fs=SR, output="sos"), x)


def bp(x: np.ndarray, lo: float, hi: float) -> np.ndarray:
    return sosfilt(butter(2, [lo, hi], "bandpass", fs=SR, output="sos"), x)


def norm(x: np.ndarray, level: float) -> np.ndarray:
    return x * (level / (np.sqrt(np.mean(x ** 2)) + 1e-12))


def add(buf: np.ndarray, start: float, wave: np.ndarray) -> None:
    i = int(start * SR)
    if 0 <= i < len(buf):
        buf[i:i + len(wave)] += wave[:len(buf) - i]


def chord(scale, degree: int, extra=()) -> list[int]:
    """Semitones above the key of the diatonic triad on `degree`, plus `extra` scale steps above it (6 = 7th, 8 = 9th)."""
    return [scale[(degree + k) % 7] + 12 * ((degree + k) // 7) for k in (0, 2, 4, *extra)]


def voice(tones, center: int) -> list[int]:
    """Each tone moved to the octave nearest `center`, so chord changes move by small steps."""
    return sorted(t + 12 * round((center - t) / 12) for t in tones)


def pad(buf, start: float, dur: float, notes, rng, fade: float = 2.0, table=SOFT, cents: float = 6.0) -> None:
    """Detuned sustained chord over [start, start + dur + fade]; fades `fade` s in and out so chords crossfade."""
    n = max(0, min(int((dur + fade) * SR), len(buf) - int(start * SR)))
    if n:
        w = sum(osc(hz(m) * 2 ** (c / 1200), n, table, rng.random()) for m in notes for c in (-cents, cents))
        add(buf, start, w * env(n, fade, fade) / len(notes))


def pluck(m: float, dur: float, table=SOFT, decay: float = 0.5) -> np.ndarray:
    n = int(dur * SR)
    return osc(hz(m), n, table) * env(n, 0.004, min(0.1, dur / 2), decay)


def piano(m: float, dur: float) -> np.ndarray:
    """Soft piano-like note: bright hammer tone fading fast over a mellow body; higher notes ring shorter."""
    n, f = int(dur * SR), hz(m)
    t, k = np.arange(n) / SR, (262 / f) ** 0.5
    w = 0.6 * osc(f, n, BRIGHT) * np.exp(-t / (0.3 * k)) + osc(f * 1.0012, n, SOFT, 0.25) * np.exp(-t / (2.5 * k))
    return w * env(n, 0.005, 0.25)


def bell(m: float, dur: float, cents: float = 0.0) -> np.ndarray:
    """Music-box / bell strike: inharmonic partials, the upper ones dying fastest."""
    n, f = int(dur * SR), hz(m) * 2 ** (cents / 1200)
    t = np.arange(n) / SR
    w = sum(a * osc(f * r, n) * np.exp(-t / d) for r, a, d in ((1, 1, 1.6), (2.76, .3, .5), (5.4, .1, .15)))
    return w * env(n, 0.004, 0.5)


def thump(dur: float = 0.4) -> np.ndarray:
    """Soft heartbeat: a low sine falling from 80 to 42 Hz."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    return osc(42 + 38 * np.exp(-t / 0.04), n) * env(n, 0.006, 0.1, 0.1)


def reverb(x: np.ndarray, rng, decay: float, wet: float, bright: float = 0.2) -> np.ndarray:
    """Convolution with a darkened decaying-noise impulse response; `decay` = seconds to -60 dB."""
    t = np.arange(int(decay * SR)) / SR
    ir = lfilter([bright], [1, bright - 1], rng.standard_normal(len(t)) * np.exp(-6.9 * t / decay))
    ir = np.concatenate([np.zeros(int(0.03 * SR)), ir / np.sqrt(np.sum(ir ** 2))])  # 30 ms pre-delay
    return (1 - wet) * x + wet * fftconvolve(x, ir)[:len(x)]


def _eerie(rng, n: int) -> np.ndarray:
    key = int(rng.integers(33, 41))  # drone on A1..E2
    drone = sum(osc(hz(key + o) * 2 ** (c / 1200), n, SOFT, rng.random()) for o in (0, 12) for c in (-5, 5))
    drone *= 0.7 + 0.3 * lfo(n, rng.uniform(0.03, 0.07), rng)
    cluster, s = np.zeros(n), 0.0
    while s < n / SR:  # dissonant cluster, revoiced every 10-18 s
        length = rng.uniform(10, 18)
        pad(cluster, s, length, [key + 24 + i for i in CLUSTERS[rng.integers(len(CLUSTERS))]], rng, fade=4.0)
        s += length
    cluster *= 1 - 0.4 * lfo(n, rng.uniform(0.5, 1.5), rng)  # slow tremolo
    noise, c = rng.standard_normal(n), rng.uniform(220, 380)
    wind = sum(bp(noise, f / 1.2, f * 1.2) * lfo(n, rng.uniform(0.02, 0.08), rng) ** 2 for f in (c, 1.7 * c, 2.6 * c))
    bells, s, cents = np.zeros(n), rng.uniform(2, 5), rng.uniform(10, 25)
    while s < n / SR - 3:  # sparse sour music box: two copies a few cents apart beat against each other
        m = key + 36 + int(rng.choice(BELL_NOTES)) + 12 * (rng.random() < 0.25)
        add(bells, s, rng.uniform(0.5, 1) * (bell(m, 5, -cents) + bell(m, 5, cents)))
        s += rng.uniform(2.5, 8)
    mix = norm(lp(drone, 350), 0.5) + norm(lp(cluster, 900), 0.3) + norm(wind, 0.22) + 0.12 * bells
    return reverb(mix, rng, 5.0, 0.5)


def _mystery(rng, n: int) -> np.ndarray:
    key = int(rng.integers(36, 44))  # C2..G2
    beat = 60 / rng.uniform(64, 80)
    prog = MINOR_PROGS[rng.integers(len(MINOR_PROGS))]
    extra = (6,) if rng.random() < 0.5 else ()  # minor 7ths on some seeds
    center, order = int(rng.integers(17, 23)), ARPS[rng.integers(len(ARPS))]
    span, step = 8 * beat, beat / 2 if rng.random() < 0.6 else beat
    pads, plucks = np.zeros(n), np.zeros(n)
    for k in range(int(n / SR / span) + 1):  # two bars per chord
        tones = chord(MINOR, prog[k % 4], extra)
        pad(pads, k * span, span, [key + m for m in voice(tones, center)], rng, fade=2.5)
        arp = [key + m for m in voice(tones, center + 12)]
        for j in range(int(span / step)):
            if rng.random() > 0.2:
                add(plucks, k * span + j * step, rng.uniform(0.6, 1) * pluck(arp[order[j % 4] % len(arp)], 3 * step, decay=1.5 * step))
    drone = sum(osc(hz(key + o) * 2 ** (c / 1200), n, SOFT, rng.random()) for o in (0, 12) for c in (-3, 3))
    drone *= 0.75 + 0.25 * lfo(n, rng.uniform(0.03, 0.06), rng)
    mix = norm(lp(drone, 300), 0.45) + norm(lp(pads, 1200), 0.35) + norm(lp(plucks, 1800), 0.22)
    return reverb(mix, rng, 3.5, 0.35)


def _tense(rng, n: int) -> np.ndarray:
    key = int(rng.integers(33, 41))
    beat = 60 / rng.uniform(90, 115)
    riff, moves = OSTINATI[rng.integers(len(OSTINATI))], MOVES[rng.integers(len(MOVES))]
    pulse, hits, ticks = np.zeros(n), np.zeros(n), np.zeros(n)
    for k in range(int(n / SR / (beat / 2)) + 1):  # eighth-note ostinato
        m = key + 12 + moves[(k // 32) % 4] + riff[k % 8]
        add(pulse, k * beat / 2, (1.0 if k % 4 == 0 else 0.7) * pluck(m, 0.45 * beat, decay=0.12))
    for k in range(int(n / SR / (2 * beat)) + 1):  # lub-dub on beats 1 and 3
        add(hits, 2 * k * beat, thump())
        add(hits, 2 * k * beat + 0.24, 0.6 * thump())
    hop, rate, creep = 64, 1 / rng.uniform(25, 40), np.zeros(n)
    tc = np.arange(0, n + hop, hop) / SR  # glide and loudness change slowly: compute them once per 64 samples
    for iv in CREEPS[rng.integers(len(CREEPS))]:  # Shepard-Risset pad: rises forever, never gets higher
        for k in range(5):
            pos = (k + rate * tc) % 5
            loud = np.repeat(np.sin(np.pi * pos / 5) ** 4, hop)[:n]
            creep += loud * osc(np.repeat(hz(key + iv) * 2 ** pos, hop)[:n], n, SINE, rng.random())
    tn = int(0.03 * SR)
    tick = bp(rng.standard_normal(tn), 5000, 9000) * env(tn, 0.0005, 0.01, 0.004)
    tick /= np.abs(tick).max()
    sub = int(rng.integers(1, 3))  # ticks per beat
    for k in range(int(n / SR * sub / beat) + 1):
        add(ticks, k * beat / sub, (1.0 if k % 2 == 0 else 0.6) * tick)
    mix = norm(lp(pulse, 700), 0.35) + norm(lp(creep, 1500), 0.3) + 0.5 * hits + 0.15 * ticks
    return reverb(mix, rng, 2.5, 0.25)


def _sad(rng, n: int) -> np.ndarray:
    key = int(rng.integers(45, 53))  # A2..E3
    beat = 60 / rng.uniform(60, 70)
    prog = MINOR_PROGS[rng.integers(len(MINOR_PROGS))]
    bar, per, center = 4 * beat, int(rng.integers(1, 3)), int(rng.integers(10, 16))  # chord lasts `per` bars
    roll, restrike = rng.uniform(0.03, 0.08), rng.random() < 0.5
    keys, strings = np.zeros(n), np.zeros(n)
    for b in range(int(n / SR / bar) + 1):  # struck every bar, so it never decays to nothing
        s, tones = b * bar, chord(MINOR, prog[b // per % 4])
        notes = [key + m for m in voice(tones, center)]
        add(keys, s, 0.8 * piano(key - 12 + tones[0] % 12, bar + 0.3))
        for i, m in enumerate(notes):  # rolled chord, sometimes struck again softly on beat 3
            add(keys, s + i * roll, 0.5 * piano(m, (bar / 2 if restrike else bar) + 0.3))
            if restrike:
                add(keys, s + bar / 2 + i * roll, 0.3 * piano(m, bar / 2 + 0.3))
        if b % per == 0:
            pad(strings, s, per * bar, notes, rng, fade=2.0)
    idx = int(rng.integers(3, 6))
    for b in range(int(n / SR / beat)):  # sparse pentatonic notes, never on the chord change
        if b % 4 and rng.random() < 0.22:
            idx = int(np.clip(idx + rng.choice([-2, -1, 1, 2]), 3, len(PENTA) - 1))
            add(keys, b * beat, 0.3 * rng.uniform(0.6, 1) * piano(key + 12 + PENTA[idx], 3))
    mix = norm(lp(keys, 2500), 0.5) + norm(lp(strings, 1000), 0.2)
    return reverb(mix, rng, 5.5, 0.45, bright=0.15)


def _wonder(rng, n: int) -> np.ndarray:
    key = int(rng.integers(48, 56))  # C3..G3
    scale = LYDIAN if rng.random() < 0.5 else MAJOR
    beat = 60 / rng.uniform(70, 88)
    prog = BRIGHT_PROGS[rng.integers(len(BRIGHT_PROGS))]
    extra = (8,) if rng.random() < 0.6 else ()  # add9 on some seeds
    center, span = int(rng.integers(5, 10)), 8 * beat
    step, skip = beat / int(rng.choice([3, 4])), rng.uniform(0.15, 0.35)  # triplet or sixteenth shimmer
    pads, bass, sparkle = np.zeros(n), np.zeros(n), np.zeros(n)
    j = int(rng.integers(8))
    for k in range(int(n / SR / span) + 1):
        tones = chord(scale, prog[k % 4], extra)
        pad(pads, k * span, span, [key + m for m in voice(tones, center)], rng, fade=3.0, cents=8.0)
        pad(bass, k * span, span, [key - 12 + tones[0] % 12], rng, fade=3.0, table=SINE, cents=2.0)
        run = sorted({key + m for c in (24, 31) for m in voice(tones, c)})  # up and down two octaves
        cycle = 2 * len(run) - 2
        for i in range(int(span / step)):
            j += 1
            if rng.random() > skip:
                note = run[min(j % cycle, cycle - j % cycle)]
                add(sparkle, k * span + i * step, rng.uniform(0.5, 1) * pluck(note, 2.0, GLASS, decay=0.8))
    mix = norm(lp(pads, 2000), 0.5) + norm(lp(bass, 400), 0.3) + norm(sparkle, 0.12)
    return reverb(mix, rng, 6.0, 0.55, bright=0.3)


def _comedy(rng, n: int) -> np.ndarray:
    """Bouncy oom-pah: staccato bass on the beats, chord stabs on the offbeats, a swung marimba-like tune on top."""
    key = int(rng.integers(48, 56))  # C3..G3
    beat = 60 / rng.uniform(112, 128)
    prog = BRIGHT_PROGS[rng.integers(len(BRIGHT_PROGS))]
    line, walk = BASSLINES[rng.integers(len(BASSLINES))], rng.random() < 0.5  # walk: beat 4 leads into the next root
    bar, center, swing = 4 * beat, int(rng.integers(7, 12)), rng.uniform(0.03, 0.1) * beat
    bass, stabs, tune = np.zeros(n), np.zeros(n), np.zeros(n)
    bars = int(n / SR / bar) + 1
    motifs = []  # per 8 bars, a 2-bar call and a 2-bar answer: indexes into MAJOR_PENTA, None = rest
    for _ in range(bars // 8 + 1):
        pair, idx = [], int(rng.integers(2, 6))
        for _ in range(2):
            notes = []
            for j in range(16):  # eighths; rests never on beats 1 and 3
                if j % 4 and rng.random() < 0.35:
                    notes.append(None)
                else:
                    idx = int(np.clip(idx + rng.choice([-2, -1, 1, 1, 2]), 0, len(MAJOR_PENTA) - 1))
                    notes.append(idx)
            pair.append(notes)
        motifs.append(pair)
    for b in range(bars):
        tones, s = chord(MAJOR, prog[b % 4]), b * bar
        root, nxt = key - 12 + tones[0] % 12, key - 12 + chord(MAJOR, prog[(b + 1) % 4])[0] % 12
        for i, step in enumerate(line):
            add(bass, s + i * beat, pluck(nxt - 1 if walk and i == 3 else root + step, 0.3 * beat, decay=0.08))
            for m in voice(tones, center):
                add(stabs, s + (i + 0.5) * beat + swing, pluck(key + m, 0.22 * beat, decay=0.05))
        notes = motifs[b // 8][(b // 2) % 2][8 * (b % 2):8 * (b % 2) + 8]
        for j, idx in enumerate(notes):
            if idx is not None:
                m = key + 12 + MAJOR_PENTA[idx]
                if j % 4 == 0:  # beats 1 and 3 land on a chord tone
                    m = min((key + 12 + t + o for t in tones for o in (-12, 0, 12)), key=lambda c: abs(c - m))
                add(tune, s + j * beat / 2 + (swing if j % 2 else 0), rng.uniform(0.7, 1) * pluck(m, 0.6 * beat, GLASS, 0.12))
    mix = norm(lp(bass, 900), 0.4) + norm(lp(stabs, 2500), 0.22) + norm(lp(tune, 4000), 0.25)
    return reverb(mix, rng, 1.2, 0.15, bright=0.3)


COMPOSERS = {"eerie": _eerie, "mystery": _mystery, "tense": _tense, "sad": _sad, "wonder": _wonder, "comedy": _comedy}


def render(mood: str, seed: int = 1, seconds: float = 75.0) -> np.ndarray:
    """Mono track of exactly int(seconds * SR) samples, peak <= 0.9, faded in ~2 s and out ~3 s."""
    if mood not in MOODS:
        raise ValueError(f"unknown mood {mood!r}, expected one of {MOODS}")
    n = int(seconds * SR)
    x = COMPOSERS[mood](np.random.default_rng([MOODS.index(mood), seed]), n)
    x = sosfilt(butter(2, 30, "highpass", fs=SR, output="sos"), x)  # sub-rumble only eats headroom
    x -= 0.75 * sosfiltfilt(butter(2, [1000, 4000], "bandpass", fs=SR, output="sos"), x)  # ~12 dB dip where speech lives
    x = norm(x, 0.15)
    t = np.arange(n) / SR
    x *= (0.5 - 0.5 * np.cos(np.pi * np.clip(t / 2, 0, 1))) * (0.5 - 0.5 * np.cos(np.pi * np.clip((n / SR - t) / 3, 0, 1)))
    return x * min(1.0, 0.89 / np.abs(x).max())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mood", choices=MOODS, help="only this mood")
    parser.add_argument("--count", type=int, default=4, help="tracks per mood; track NN uses seed NN")
    parser.add_argument("--seconds", type=float, default=75.0)
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent.parent / "mpt_home/storage/bgm")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    for mood in [args.mood] if args.mood else MOODS:
        for seed in range(1, args.count + 1):
            mp3 = args.out / f"{mood}_{seed:02d}.mp3"
            wav = mp3.with_suffix(".wav")
            scipy.io.wavfile.write(wav, SR, (render(mood, seed, args.seconds) * 32767).astype(np.int16))
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(wav), "-b:a", "192k", str(mp3)], check=True)
            wav.unlink()
            print(mp3)
    return 0


if __name__ == "__main__":
    sys.exit(main())
