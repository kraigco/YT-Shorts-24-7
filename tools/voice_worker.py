"""Chatterbox voice worker for voices.ChatterboxEngine, run by .venv-voices' python (Chatterbox needs transformers 5.2,
which .venv must not get; that venv: torch 2.6 cu124, chatterbox-tts 0.1.7, kokoro 0.9.4).

Loads Chatterbox once (30 to 75 s; on the graphics card when there is one), then answers each stdin line
{"text", "prompt", "exaggeration", "cfg_weight", "out"} with one stdout line: {"ok": out} once the 16-bit mono wav is
written to out, or {"error": message}. Exits when stdin closes, or after VOICE_WORKER_IDLE seconds (120) with no
line: the model fills a 4 GB card, which local images need. Chatterbox (MIT) hides Resemble's Perth watermark in
every line it makes."""
import json
import os
import queue
import sys
import threading
import wave


def main() -> None:
    # Answers go to the real stdout; anything else printed, by Python or C code, goes to stderr instead.
    answer = os.fdopen(os.dup(sys.stdout.fileno()), "w")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    os.environ.setdefault("TQDM_DISABLE", "1")  # no progress bar per line in dashboard.log
    idle = float(os.environ.get("VOICE_WORKER_IDLE", 120))
    import torch
    from chatterbox.tts import ChatterboxTTS
    model = ChatterboxTTS.from_pretrained(device="cuda" if torch.cuda.is_available() else "cpu")
    asks = queue.Queue()  # stdin read in a thread, so waiting for a line can time out
    threading.Thread(target=lambda: [asks.put(x) for x in sys.stdin] + [asks.put("")], daemon=True).start()
    while True:
        try:
            line = asks.get(timeout=idle)
        except queue.Empty:
            break
        if not line:  # stdin closed
            break
        if not line.strip():
            continue
        try:
            ask = json.loads(line)
            audio = model.generate(ask["text"], audio_prompt_path=ask["prompt"],
                                   exaggeration=float(ask["exaggeration"]), cfg_weight=float(ask["cfg_weight"]))
            pcm = (audio.squeeze(0).cpu().numpy().clip(-1, 1) * 32767).astype("<i2")
            with wave.open(ask["out"], "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(model.sr), w.writeframes(pcm.tobytes())
            reply = {"ok": ask["out"]}
        except Exception as e:  # one bad line must not stop the worker
            reply = {"error": f"{type(e).__name__}: {e}"}
        answer.write(json.dumps(reply) + "\n")
        answer.flush()
    os._exit(0)  # the stdin thread may still be reading: skip the shutdown that would wait on it


if __name__ == "__main__":
    main()
