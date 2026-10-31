"""Polished motion graphics over a finished picture: captions that pop word by word, the hook's title, transitions and
an animated subscribe end card, drawn as a web page and recorded by HyperFrames (HeyGen's open-source renderer,
Apache-2.0, free, on this PC: tools/hyperframes, pinned). Each channel writes its own page (lantern_motion.py,
skit_motion.py); this renders it. The graphics card is never used: Chrome draws in software, so image and voice
models keep the 4 GB.

Setup, once: cd tools/hyperframes && npm install (Node 22+, ffmpeg, Chrome). Without it, ready() is False and the
pipelines keep their own captions."""
import os
import shutil
import threading
import time
from pathlib import Path

import pipeline as p

HERE = p.ROOT / "tools" / "hyperframes"
VENDOR = HERE / "vendor"  # gsap.min.js and the .woff2 fonts, so a render never needs the internet
CLI = HERE / "node_modules" / ".bin" / ("hyperframes.cmd" if os.name == "nt" else "hyperframes")
WORKERS = 3  # Chrome processes per render; more only fight the image and voice models for the 4 cores
TIMEOUT = 15 * 60  # seconds; a stuck render falls back to the plain captions (a Short's; an episode passes its own)
_lock = threading.Lock()  # ponytail: one render at a time across both channels; each already uses every core


def ready() -> bool:
    return CLI.exists() and (VENDOR / "gsap.min.js").exists()


def project(folder: Path, html: str, base: Path) -> Path:
    """A fresh HyperFrames project in folder: index.html, the base video (the picture under the graphics, with its
    final sound) as assets/base.mp4, and the vendored script and fonts as assets/."""
    shutil.rmtree(folder, ignore_errors=True)
    (folder / "assets" / "fonts").mkdir(parents=True)
    shutil.copy2(VENDOR / "gsap.min.js", folder / "assets" / "gsap.min.js")
    for font in (VENDOR / "fonts").glob("*.woff2"):
        shutil.copy2(font, folder / "assets" / "fonts" / font.name)
    shutil.copy2(base, folder / "assets" / "base.mp4")
    (folder / "index.html").write_text(html, encoding="utf-8")
    return folder


def render(folder: Path, out: Path, fps: int = 30, cancelled=None, timeout: float = TIMEOUT) -> None:
    """Records folder's index.html to out (mp4) with the base video's own sound copied back unchanged: HyperFrames
    re-levels audio, and the pipelines already did. Raises on failure, or after timeout s; out is only replaced when
    it worked."""
    silent, part = out.with_suffix(".hf.mp4"), out.with_suffix(".part.mp4")
    env = {**os.environ, "HYPERFRAMES_NO_TELEMETRY": "1", "DO_NOT_TRACK": "1"}
    while not _lock.acquire(timeout=1):  # waiting on the other channel's render: Cancel still works
        if cancelled and cancelled():
            raise p.Cancelled("cancelled")
    deadline = time.monotonic() + timeout  # held since the loop; released when the render ends, however it ends
    try:
        proc = p.run_cmd([str(CLI), "render", str(folder), "-o", str(silent), "-f", str(fps), "--no-browser-gpu",
                          "-w", str(WORKERS), "--crf", "18", "--quiet", "--strict"],
                         lambda: bool(cancelled and cancelled()) or time.monotonic() > deadline,
                         cwd=HERE, env=env, text=True, encoding="utf-8", errors="replace")
    except p.Cancelled:
        silent.unlink(missing_ok=True)
        if cancelled and cancelled():
            raise
        raise RuntimeError(f"HyperFrames took over {timeout / 60:.0f} minutes") from None
    finally:
        _lock.release()
    if proc.returncode != 0 or not silent.exists():
        silent.unlink(missing_ok=True)
        raise RuntimeError(f"HyperFrames failed: {(proc.stderr or proc.stdout).strip()[-500:]}")
    mux = p.run_cmd(["ffmpeg", "-loglevel", "error", "-y", "-i", str(silent), "-i", str(folder / "assets" / "base.mp4"),
                     "-map", "0:v", "-map", "1:a", "-c", "copy", "-shortest", "-movflags", "+faststart", str(part)],
                    cancelled, text=True, encoding="utf-8", errors="replace")
    silent.unlink(missing_ok=True)
    if mux.returncode != 0:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg failed: {mux.stderr.strip()[-500:]}")
    os.replace(part, out)
