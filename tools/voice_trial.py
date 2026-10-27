"""Throwaway voice trial (Roommate Wars, Task 1): says the test scene's lines with one engine and times it.

    .venv\\Scripts\\python tools\\voice_trial.py pocket
    .venv-voices\\Scripts\\python tools\\voice_trial.py kokoro        (run before chatterbox/cosyvoice: makes the prompts)
    .venv-voices\\Scripts\\python tools\\voice_trial.py chatterbox
    .venv-voices\\Scripts\\python tools\\voice_trial.py cosyvoice

Writes out/voice-trial/<engine>/01.wav ... (an optional 2nd argument overrides out/voice-trial) and prints load time,
generation time, real-time factor and per-line duration/peak. Chatterbox and CosyVoice clone the Kokoro-made
out/voice-trial/prompts/<who>.wav. CosyVoice's code (commit 074ca6d, Matcha-TTS dd9105b) is unzipped into
.venv-voices/src/CosyVoice; its deps: onnxruntime openai-whisper inflect wetext HyperPyYAML modelscope hydra-core
lightning x-transformers matplotlib gdown wget tiktoken pyworld pyarrow==18.1.0.
ponytail: one venv, but Chatterbox needs transformers==5.2.0 and CosyVoice transformers==4.51.3; pip-swap before each.
"""
import json
import sys
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
LINES = [  # (who, face, text): used until channels/skits/test_scene.json exists
    ("Ben", "shocked", "Jake. Why is the fridge SCREAMING?"),
    ("Jake", "smug", "No idea. Maybe it's hungry."),
    ("Ben", "angry", "Fridges don't get hungry, Jake."),
    ("Jake", "laughing", "This one does. Open it."),
    ("Mia", "smug", "Relax. I swapped your phone ringtone. You're the fridge."),
    ("Jake", "laughing", "Subscribe, or Mia pranks you next!"),
]
POCKET = {"Jake": "michael", "Ben": "marius", "Mia": "eve"}
KOKORO = {"Jake": "am_puck", "Ben": "am_fenrir", "Mia": "af_heart"}  # VOICES.md: C+, C+, A
PROMPT_TEXT = "Okay, so here's the thing. I was just making a sandwich, and then the whole kitchen went quiet."


def lines() -> list[tuple[str, str, str]]:
    scene = ROOT / "channels" / "skits" / "test_scene.json"
    if scene.exists():
        return [(l["who"], l["face"], l["say"]) for l in json.loads(scene.read_text(encoding="utf-8"))["lines"]]
    return LINES


def write_wav(path: Path, audio: np.ndarray, sr: int) -> None:
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(sr), w.writeframes(pcm.tobytes())


def device() -> str:
    import torch
    return "cuda" if torch.cuda.is_available() else "cpu"


def pocket():
    from pocket_tts import TTSModel
    model = TTSModel.load_model()
    states = {who: model.get_state_for_audio_prompt(v) for who, v in POCKET.items()}
    return model.sample_rate, lambda text, who, face: model.generate_audio(states[who], text).float().numpy()


def kokoro():
    from kokoro import KPipeline
    pipe = KPipeline(lang_code="a", device="cpu", repo_id="hexgrad/Kokoro-82M")  # CPU: the GPU makes backgrounds

    def say(text, who, face):
        return np.concatenate([r.audio.numpy() for r in pipe(text, voice=KOKORO[who])])
    return 24000, say


def prompt(who: str) -> str:
    return str(OUT / "prompts" / f"{who}.wav")


def make_prompts(say) -> None:
    (OUT / "prompts").mkdir(parents=True, exist_ok=True)
    for who in KOKORO:
        write_wav(Path(prompt(who)), say(PROMPT_TEXT, who, "neutral"), 24000)


def chatterbox():
    from chatterbox.tts import ChatterboxTTS
    model = ChatterboxTTS.from_pretrained(device=device())

    def say(text, who, face):
        wav = model.generate(text, audio_prompt_path=prompt(who), exaggeration=0.7 if face in ("shocked", "angry") else 0.5)
        return wav.squeeze(0).cpu().numpy()
    return model.sr, say


def cosyvoice():
    src = Path(sys.prefix) / "src" / "CosyVoice"
    sys.path[:0] = [str(src), str(src / "third_party" / "Matcha-TTS")]
    from huggingface_hub import snapshot_download
    from cosyvoice.cli.cosyvoice import AutoModel
    model = AutoModel(model_dir=snapshot_download("FunAudioLLM/CosyVoice2-0.5B"))

    def say(text, who, face):
        if face == "laughing":
            text = "[laughter] " + text
        parts = model.inference_instruct2(text, f"Say it in a {face} voice.<|endofprompt|>", prompt(who))
        return np.concatenate([p["tts_speech"].squeeze(0).cpu().numpy() for p in parts])
    return model.sample_rate, say


if __name__ == "__main__":
    engine = sys.argv[1]
    OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "out" / "voice-trial"
    t = time.perf_counter()
    sr, say = globals()[engine]()
    load = time.perf_counter() - t
    if engine == "kokoro":
        make_prompts(say)
    folder = OUT / engine
    folder.mkdir(parents=True, exist_ok=True)
    gen = audio_s = 0.0
    for i, (who, face, text) in enumerate(lines(), 1):
        t = time.perf_counter()
        audio = say(text, who, face)
        gen += time.perf_counter() - t
        audio_s += len(audio) / sr
        peak = float(np.abs(audio).max())
        print(f"{i:02d} {who:<4} {face:<8} {len(audio) / sr:5.2f}s peak {peak:.2f}{' CLIPS' if peak >= 1 else ''}")
        write_wav(folder / f"{i:02d}.wav", audio, sr)
    print(f"{engine}: load {load:.1f}s, generate {gen:.1f}s for {audio_s:.1f}s of speech, RTF {gen / audio_s:.2f}")
    print(f"wavs: {folder}")
