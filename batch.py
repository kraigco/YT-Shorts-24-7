"""The week's Shorts with no dashboard, for GitHub Actions (.github/workflows/weekly.yml) while the PC is off:
Gemini picks fresh topics in the niche, each runs to a finished video with Cloudflare images, and each upload kit
(video, thumbnail, text to paste) lands in one folder for the release.

    python batch.py [--count 7] [--out out] [--avoid titles.txt]

--avoid lists the stories already made, one per line; out/titles.txt is that list plus this run's, for next time.
"""
import argparse
import os
import shutil
import sys
from pathlib import Path

import pipeline as p
import runner


def main(argv: list[str] | None = None) -> int:
    args = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    args.add_argument("--count", type=int, default=7)
    args.add_argument("--out", type=Path, default=Path("out"))
    args.add_argument("--avoid", type=Path)
    a = args.parse_args(argv)
    p.load_env()
    os.environ.setdefault("LOCAL_IMAGES", "cloud")  # no graphics card on GitHub's machines
    os.environ.setdefault("KIT_DIR", "off")
    made = runner._lines(a.avoid) if a.avoid else []
    topics = p.suggest_topics(made, n=a.count, niche=os.environ.get("NICHE", ""))
    a.out.mkdir(parents=True, exist_ok=True)
    count = 0
    for topic in topics:
        job = p.new_job(topic)
        runner.advance(job)
        files, post = runner.kit(job)
        if p.get_status(job) != "rendered" or not files:
            note = runner.read_note(job)
            print(f"Skipped {job.name}: {note or 'not finished'}", flush=True)
            if "quota" in note.lower() or "used up" in note.lower():  # the rest would hit it too: keep what's made
                print("Free quota used up: stopping here.", flush=True)
                break
            continue
        slug = p.slugify(p.post_title(job))
        for f in files:  # slug.mp4, slug-thumbnail.jpg
            shutil.copy2(f, a.out / (f"{slug}{f.suffix}" if f.stem == "video" else f"{slug}-{f.name}"))
        (a.out / f"{slug}.txt").write_text(post + runner.POST_TIPS, encoding="utf-8")
        made.append((job / "topic.txt").read_text(encoding="utf-8").split(":", 1)[0].strip())
        count += 1
        print(f"Made {slug}", flush=True)
    (a.out / "titles.txt").write_text("".join(f"{t}\n" for t in made), encoding="utf-8")
    return 0 if count else 1


if __name__ == "__main__":
    sys.exit(main())
