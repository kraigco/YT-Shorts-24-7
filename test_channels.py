import json, tempfile
from pathlib import Path

import channels
import pipeline


def temp_jobs():
    orig, pipeline.JOBS = pipeline.JOBS, Path(tempfile.mkdtemp())
    return lambda: setattr(pipeline, "JOBS", orig)


def test_old_jobs_are_lantern():
    job = Path(tempfile.mkdtemp())  # every job made before the switch: no channel.txt
    assert channels.job_channel(job).key == "lantern" and channels.job_channel(job).kind == "shorts"


def test_unknown_channel_is_lantern():
    job = Path(tempfile.mkdtemp())
    (job / "channel.txt").write_text("cooking\n", encoding="utf-8")
    assert channels.job_channel(job).key == "lantern" and channels.get("cooking").key == "lantern"
    (job / "channel.txt").write_text("skits\n", encoding="utf-8")
    assert channels.job_channel(job).kind == "skit"


def test_new_job_tags_channel():
    restore = temp_jobs()
    try:
        skit_job = pipeline.new_job("The fridge prank", channel="skits")
        lantern_job = pipeline.new_job("The Mothman")
    finally:
        restore()
    assert (skit_job / "channel.txt").read_text(encoding="utf-8") == "skits"
    assert not (lantern_job / "channel.txt").exists()  # Lantern jobs look exactly as before
    assert pipeline.get_status(skit_job) == "drafted"


def test_paths_per_channel():
    lantern, skits = channels.get("lantern"), channels.get("skits")
    assert channels.topics_file(lantern) == pipeline.ROOT / "topics.txt"
    assert channels.niche_file(lantern) == pipeline.ROOT / "niche.txt"
    assert channels.token_file(lantern) == pipeline.YOUTUBE_TOKEN
    assert channels.topics_file(skits) == pipeline.ROOT / "channels" / "skits" / "topics.txt"
    assert channels.token_file(skits) == pipeline.ROOT / "channels" / "skits" / "youtube_token.json"
    assert channels.suggestions_file(lantern).name == ".suggestions.json"
    assert channels.suggestions_file(skits).name == ".suggestions-skits.json"
    assert (lantern.id_env, skits.id_env) == ("YOUTUBE_CHANNEL_ID", "SKITS_CHANNEL_ID")


def test_skit_caption_has_no_format_line():
    job = Path(tempfile.mkdtemp())
    (job / "channel.txt").write_text("skits", encoding="utf-8")
    (job / "skit.json").write_text(json.dumps({"title": "He thought the fridge was screaming",
                                               "description": "Ben blames Jake. Mia did it.",
                                               "tags": ["RoommateWars", "prank"], "lines": []}), encoding="utf-8")
    text = pipeline.caption(job)
    assert text.startswith("He thought the fridge was screaming") and "Mia did it." in text
    assert "#RoommateWars #prank" in text and "Format:" not in text


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
