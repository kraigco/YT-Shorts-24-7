import json, os, tempfile
from pathlib import Path

os.environ["KIT_DIR"] = "off"  # never the real OneDrive
import batch
import pipeline as p
import runner


def test_batch_makes_kits_and_carries_the_avoid_list():
    # Gemini is asked to avoid what is already made; a job that fails is skipped; each made video's kit lands in
    # out/ under its title's slug; titles.txt is the old list plus this run's, for next week.
    d, asked = Path(tempfile.mkdtemp()), []
    def suggest(avoid, n=5, theme="", niche=""):
        asked.append((list(avoid), n))
        return ["Mothman: red eyes over Point Pleasant [90% viral]", "Fails: never finishes"]
    def advance(job):
        if "Mothman" in (job / "topic.txt").read_text(encoding="utf-8"):
            (job / "scenes.json").write_text(json.dumps({"title": "Mothman Was Real?", "hashtags": ["mothman"],
                                                         "caption": "Point Pleasant, 1966.", "scenes": []}))
            (job / "video.mp4").write_bytes(b"mp4")
            (job / "thumbnail.jpg").write_bytes(b"jpg")
            p.set_status(job, "rendered")
        else:
            runner.note(job, "Failed: quota")
    (d / "avoid.txt").write_text("Jersey Devil\n", encoding="utf-8")
    orig = (p.JOBS, p.suggest_topics, runner.advance)
    p.JOBS, p.suggest_topics, runner.advance = d / "jobs", suggest, advance
    try:
        assert batch.main(["--count", "2", "--out", str(d / "out"), "--avoid", str(d / "avoid.txt")]) == 0
        out = d / "out"
        assert asked == [(["Jersey Devil"], 2)]
        assert sorted(f.name for f in out.iterdir()) == ["mothman-was-real-thumbnail.jpg", "mothman-was-real.mp4",
                                                         "mothman-was-real.txt", "titles.txt"]
        assert (out / "titles.txt").read_text(encoding="utf-8") == "Jersey Devil\nMothman\n"
        post = (out / "mothman-was-real.txt").read_text(encoding="utf-8")
        assert post.startswith("Mothman Was Real? #shorts #viralshorts #mothman") and "\n\nPoint Pleasant, 1966.\n\n#mothman" in post
        p.suggest_topics = lambda avoid, n=5, theme="", niche="": ["Fails: again"]
        assert batch.main(["--count", "1", "--out", str(d / "out2")]) == 1  # nothing made: the run fails
        # A used-up quota (shared with the PC) stops the run: the rest would hit it too.
        tried = []
        p.suggest_topics = lambda avoid, n=5, theme="", niche="": ["Quota one: x", "Quota two: y"]
        runner.advance = lambda job: tried.append(job) or runner.note(job, "Cloudflare Workers AI free allocation used "
                                                                           "up. Retrying on the next daily run.")
        assert batch.main(["--count", "2", "--out", str(d / "out3")]) == 1 and len(tried) == 1
    finally:
        p.JOBS, p.suggest_topics, runner.advance = orig


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
