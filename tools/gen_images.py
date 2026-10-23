"""Generate one 9:16 image per scene with Cloudflare Workers AI (free tier).

Usage: python tools/gen_images.py jobs/<job>/scenes.json [--only 3,5]
Existing scene images are kept unless named in --only.
"""
import argparse
import base64
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx  # noqa: E402

from pipeline import ROOT, QuotaError, load_env  # noqa: E402

MODEL = "@cf/black-forest-labs/flux-2-klein-4b"
WIDTH, HEIGHT = 720, 1280


def image_ext(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    raise ValueError("unknown image format")


def todo(count: int, existing: set[int], only: set[int] | None) -> list[int]:
    if only:
        return sorted(only & set(range(1, count + 1)))
    return [n for n in range(1, count + 1) if n not in existing]


def is_quota(status: int, text: str) -> bool:
    # Only error bodies are searched: a 200 body is a huge base64 image that can contain any word.
    return status == 429 or (status != 200 and any(w in text.lower() for w in ("allocation", "quota")))


def generate(prompt: str, ref: Path | None) -> bytes:
    url = f"https://api.cloudflare.com/client/v4/accounts/{os.environ['CF_ACCOUNT_ID']}/ai/run/{MODEL}"
    # (None, value) parts force multipart encoding, which this model requires even without images.
    form = {"prompt": (None, prompt), "width": (None, str(WIDTH)), "height": (None, str(HEIGHT))}
    if ref:
        form["input_image_0"] = (ref.name, ref.read_bytes(), "image/png")
    resp = httpx.post(url, headers={"Authorization": f"Bearer {os.environ['CF_API_TOKEN']}"},
                      files=form, timeout=120)
    if is_quota(resp.status_code, resp.text):
        raise QuotaError("Cloudflare Workers AI free allocation used up")
    if resp.status_code != 200:
        raise RuntimeError(f"Cloudflare HTTP {resp.status_code}: {resp.text[:500]}")
    return base64.b64decode(resp.json()["result"]["image"])


def run(scenes_json: Path, only: set[int] | None = None, on_image=None) -> list[Path]:
    """on_image(done, total, scene_number) is called after each saved image."""
    scenes = json.loads(scenes_json.read_text(encoding="utf-8"))["scenes"]
    out_dir = scenes_json.parent / "scenes"
    out_dir.mkdir(exist_ok=True)
    existing = {int(p.stem) for p in out_dir.glob("[0-9][0-9].*")}
    style = (ROOT / "style.txt").read_text(encoding="utf-8").strip()
    ref = ROOT / "ref.png"
    written, numbers = [], todo(len(scenes), existing, only)
    for n in numbers:
        data = generate(f"{style} {scenes[n - 1]['image_prompt']}", ref if ref.exists() else None)
        for old in out_dir.glob(f"{n:02d}.*"):
            old.unlink()
        path = out_dir / f"{n:02d}{image_ext(data)}"
        path.write_bytes(data)  # saved one by one, so a quota error keeps earlier images
        written.append(path)
        if on_image:
            on_image(len(written), len(numbers), n)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("scenes_json", type=Path)
    parser.add_argument("--only", default="", help="comma-separated scene numbers to regenerate")
    args = parser.parse_args(argv)
    load_env()
    only = {int(n) for n in args.only.split(",") if n.strip()} or None
    for path in run(args.scenes_json, only):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
