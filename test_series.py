import json
import os
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path

import analytics
import channels
import pipeline
import series

ROOT = Path(__file__).resolve().parent


def lantern_reply(**over) -> str:
    data = {"title": "Survive the Mothman", "premise": "You spend a week in Point Pleasant in 1966, where a winged "
            "thing with red eyes is seen by the river.", "episodes_planned": 6, "hero": ["You"],
            "creature": "a tall gray figure with folded wings and glowing red eyes", "source": "Mothman",
            "locations": {"TNT area": "abandoned concrete bunkers in a misty field at night"},
            "arc": [f"Night {i}: something new happens" for i in range(1, 7)]}
    data.update(over)
    return json.dumps(data)


def skit_reply(**over) -> str:
    data = {"title": "Prank War: The Thermostat", "premise": "Jake turns the heat up, Ben strikes back.",
            "episodes_planned": 7, "hero": ["Jake", "Ben", "Mia"], "locations": {"living room": "a small living room"},
            "arc": [f"Day {i}: the war escalates" for i in range(1, 8)]}
    data.update(over)
    return json.dumps(data)


def temp_channels() -> tuple[Path, dict]:
    """Both channels pointed at a temporary folder, with the real cast.json copied in; returns it and the real table
    to restore."""
    tmp, real = Path(tempfile.mkdtemp()), dict(channels.CHANNELS)
    for key, ch in real.items():
        channels.CHANNELS[key] = replace(ch, folder=tmp / key)
    (tmp / "skits").mkdir()
    shutil.copy(ROOT / "channels" / "skits" / "cast.json", tmp / "skits" / "cast.json")
    return tmp, real


def test_parse_season():
    data = series.parse_season("```json\n" + lantern_reply() + "\n```", "shorts")
    assert data["title"] == "Survive the Mothman" and data["episodes_planned"] == 6 and len(data["arc"]) == 6
    assert data["hero"] == ["You"] and data["source"] == "Mothman" and data["creature"].startswith("a tall gray")
    assert data["locations"] == {"TNT area": "abandoned concrete bunkers in a misty field at night"}
    assert data["episodes"] == [] and data["playlist_id"] == ""
    sk = series.parse_season(skit_reply(), "skit")
    assert sk["hero"] == ["Jake", "Ben", "Mia"] and sk["episodes_planned"] == 7 and sk["episodes"] == []
    assert sk["creature"] == "" and sk["source"] == ""
    for raw, kind in ((lantern_reply(episodes_planned=9), "shorts"), (lantern_reply(episodes_planned=5), "shorts"),
                      (lantern_reply(arc=[]), "shorts"), (lantern_reply(arc=["one", "two"]), "shorts"),
                      (lantern_reply(hero=["Bigfoot"]), "shorts"), (skit_reply(hero=["Jake", "Zed"]), "skit"),
                      (skit_reply(hero=[]), "skit"), (lantern_reply(creature=""), "shorts"),
                      (lantern_reply(source=None), "shorts"), (lantern_reply(title=" "), "shorts"),
                      (lantern_reply(premise=""), "shorts"), ("not json", "shorts"), ("[]", "skit"),
                      # a real tragedy or an ad risk in the premise or arc: a broken reply, asked once more
                      (lantern_reply(premise="You must survive the collapse of the Silver Bridge."), "shorts"),
                      (lantern_reply(arc=["one"] * 5 + ["The bridge falls and 46 people died."]), "shorts"),
                      (skit_reply(premise="Jake plans a murder mystery prank."), "skit")):
        try:
            series.parse_season(raw, kind)
            assert False, raw
        except ValueError:
            pass
    assert series.parse_season(skit_reply(premise="Jake killed it with the dead fish prank."), "skit")  # comedy


def test_cast():
    orig = os.environ.get("VOICE_FILE")
    try:
        os.environ["VOICE_FILE"] = "bill_boerst"
        cast = series.cast("lantern")
        assert list(cast) == ["You"] and cast["You"] == (series.HERO, "bill_boerst")
        assert series.HERO.accessory == "beanie" and series.HERO.holds == "lantern"
        assert list(series.cast("skits")) == ["Jake", "Ben", "Mia", "Mr. Grumble"]
    finally:
        os.environ.pop("VOICE_FILE") if orig is None else os.environ.__setitem__("VOICE_FILE", orig)


def test_current_and_record():
    tmp, real = temp_channels()
    try:
        assert series.current("skits") is None and series.current("lantern") is None  # no seasons yet
        folder = series.seasons_dir("skits") / "prank-war"
        assert folder == tmp / "skits" / "seasons" / "prank-war"
        season = series.parse_season(skit_reply(episodes_planned=6, arc=list("abcdef")), "skit")
        season["episodes"] = [{"n": i, "job": f"job-{i}", "day_range": f"Day {i}", "summary": "."} for i in range(1, 7)]
        series.save(folder, season)
        assert series.current("skits") is None  # 6 of 6: finished
        season["episodes"].pop()
        series.save(folder, season)
        assert series.current("skits") == folder and series.current("lantern") is None
        series.record(folder, 6, tmp / "jobs" / "2026-11-01-prank-war-ep-6", "Day 16-18", "Mia wins the war.")
        assert series.load(folder)["episodes"][-1] == {"n": 6, "job": "2026-11-01-prank-war-ep-6",
                                                       "day_range": "Day 16-18", "summary": "Mia wins the war."}
        assert series.current("skits") is None
        series.record(folder, 6, tmp / "jobs" / "2026-11-02-prank-war-ep-6", "Day 16-19", "Ben wins.",  # a remake
                      {"rooftop": "a flat city rooftop at dusk", "living room": "another prompt"})
        eps = series.load(folder)["episodes"]
        places = series.load(folder)["locations"]  # its new place joins the season's; a known one keeps its prompt
        assert places["rooftop"] == "a flat city rooftop at dusk" and places["living room"] == "a small living room"
        assert [e["n"] for e in eps] == [1, 2, 3, 4, 5, 6] and eps[-1]["summary"] == "Ben wins."
        old, new = series.seasons_dir("skits") / "old", series.seasons_dir("skits") / "new"  # two unfinished: newest
        series.save(old, season)
        series.save(new, season)
        os.utime(old / "season.json", (1_000_000, 1_000_000))
        assert series.current("skits") == new
        job = tmp / "jobs" / "2026-11-01-prank-war-ep-6"
        job.mkdir(parents=True)
        (job / "channel.txt").write_text("skits", encoding="utf-8")
        (job / "episode.json").write_text(json.dumps({"season": "prank-war", "n": 6}), encoding="utf-8")
        where, data = series.season_of(job)
        assert where == folder and data["title"] == "Prank War: The Thermostat"
    finally:
        channels.CHANNELS.update(real)


def test_unrecord():
    # A rejected episode leaves the story so far: only its own entry, and an episode never recorded changes nothing.
    tmp, real = temp_channels()
    try:
        folder = series.seasons_dir("skits") / "prank-war"
        series.save(folder, series.parse_season(skit_reply(), "skit"))
        for n in (1, 2, 3):
            series.record(folder, n, tmp / f"ep-{n}", f"Day {n}", ".")
        series.unrecord(folder, tmp / "ep-3")
        assert [e["job"] for e in series.load(folder)["episodes"]] == ["ep-1", "ep-2"]
        os.utime(folder / "season.json", (1_000_000, 1_000_000))
        series.unrecord(folder, tmp / "ep-9")  # never recorded: the file isn't even touched
        assert (folder / "season.json").stat().st_mtime == 1_000_000
        assert len(series.load(folder)["episodes"]) == 2
    finally:
        channels.CHANNELS.update(real)


def test_propose_drops_unsourced_legends():
    tmp, real = temp_channels()
    orig = pipeline.gemini, pipeline.wikipedia_titles, pipeline.trending_searches, pipeline.source_text
    orig_comments = analytics.rival_comments
    prompts = []
    premises = [{"title": "Survive the Mothman", "premise": "Point Pleasant, 1966.", "source": "Mothman"},
                {"title": "Survive the Made Up Legend", "premise": "Nowhere.", "source": "Made Up Legend"},
                {"title": "Survive the Jersey Devil", "premise": "The Pine Barrens, 1909.", "source": "Jersey Devil"}]
    try:
        pipeline.gemini = lambda prompt, json_mode=False, images=(): prompts.append(prompt) or json.dumps(premises)
        pipeline.wikipedia_titles = lambda titles: {t: t for t in titles if t != "Made Up Legend"}
        pipeline.trending_searches = lambda: []
        pipeline.source_text = lambda topic: "The Mothman is a creature reportedly seen in Point Pleasant."
        analytics.rival_comments = lambda key: []
        picks = series.propose("lantern")
        assert [p["source"] for p in picks] == ["Mothman", "Jersey Devil"]
        assert picks[0] == premises[0]
        try:
            series.create("lantern", premises[1])
            assert False, "a season with no article"
        except ValueError:
            pass
        assert len(prompts) == 1 and not series.seasons_dir("lantern").exists()  # refused before Gemini wrote it
    finally:
        pipeline.gemini, pipeline.wikipedia_titles, pipeline.trending_searches, pipeline.source_text = orig
        analytics.rival_comments = orig_comments
        channels.CHANNELS.update(real)


def test_create_writes_season():
    tmp, real = temp_channels()
    orig = pipeline.gemini, pipeline.wikipedia_titles, pipeline.source_text, series.save
    replies, prompts, sourced = ["not json", lantern_reply(source="Wrong title")], [], []
    try:
        pipeline.gemini = lambda prompt, json_mode=False, images=(): prompts.append(prompt) or replies.pop(0)
        pipeline.wikipedia_titles = lambda titles: {t: "Mothman" for t in titles}  # after a redirect
        pipeline.source_text = lambda topic: "The Mothman is a creature reportedly seen in Point Pleasant."
        series.save = lambda folder, data: sourced.append((folder / "source.txt").exists()) or orig[3](folder, data)
        folder = series.create("lantern", {"title": "Survive the Mothman", "premise": "Point Pleasant.",
                                           "source": "mothman"})
        assert sourced == [True]  # the article is saved first: a failed save never leaves a season without it
        assert folder == tmp / "lantern" / "seasons" / "survive-the-mothman"
        data = series.load(folder)
        assert data["source"] == "Mothman" and data["episodes"] == [] and len(prompts) == 2  # retried once
        assert (folder / "source.txt").read_text(encoding="utf-8").startswith("The Mothman is a creature")
        assert "Survive the Mothman" in prompts[0] and "reportedly seen in Point Pleasant" in prompts[0]
        assert series.current("lantern") == folder
        replies[:] = ["broken", "still broken"]
        try:
            series.create("lantern", {"title": "Survive the Mothman", "premise": "Again.", "source": "Mothman"})
            assert False, "two broken replies"
        except ValueError:
            pass
        pipeline.source_text = lambda topic: ""  # offline, or a disambiguation page: no facts to follow
        try:
            series.create("lantern", {"title": "Survive the Owlman", "premise": ".", "source": "Owlman"})
            assert False, "a season with no article text"
        except ValueError:
            pass
        replies[:] = [skit_reply()]
        folder = series.create("skits", {"title": "Prank War: The Thermostat", "premise": "Heat.", "source": ""})
        assert series.load(folder)["hero"] == ["Jake", "Ben", "Mia"] and not (folder / "source.txt").exists()
        assert "Mr. Grumble" in prompts[-1]
    finally:
        pipeline.gemini, pipeline.wikipedia_titles, pipeline.source_text, series.save = orig
        channels.CHANNELS.update(real)


def test_propose_prompt_uses_signals():
    tmp, real = temp_channels()
    orig = pipeline.gemini, pipeline.wikipedia_titles, pipeline.trending_searches, pipeline.asked_block
    orig_comments = analytics.rival_comments
    prompts, asked = [], []
    try:
        pipeline.gemini = lambda prompt, json_mode=False, images=(): prompts.append(prompt) or "[]"
        pipeline.wikipedia_titles = lambda titles: {}
        pipeline.trending_searches = lambda: ["Comet Atlas", "World Series"]
        pipeline.asked_block = lambda comments: asked.append(comments) or "- VIEWERS ASKED FOR THE OWLMAN\n"
        analytics.rival_comments = lambda key: [f"a comment on {key}"]
        (tmp / "lantern").mkdir()
        (tmp / "lantern" / "niche.txt").write_text("haunted lighthouses\nand lake monsters\n", encoding="utf-8")
        assert series.propose("lantern") == []
        assert "haunted lighthouses and lake monsters" in prompts[0] and "Comet Atlas; World Series" in prompts[0]
        assert "VIEWERS ASKED FOR THE OWLMAN" in prompts[0] and asked[0] == ["a comment on lantern"]
        assert "Survive the" in prompts[0] and "Wikipedia" in prompts[0] and "No murders" in prompts[0]
        assert series.propose("skits") == []  # no niche.txt: the skits default
        assert "harmless, relatable pranks" in prompts[1] and "Comet Atlas" in prompts[1]
        assert "Prank War" in prompts[1] and "Mr. Grumble" in prompts[1] and asked[1] == ["a comment on skits"]
        series.save(series.seasons_dir("skits") / "old", json.loads(skit_reply()))  # made before: never again
        series.propose("skits")
        assert "- Prank War: The Thermostat" in prompts[2]
    finally:
        pipeline.gemini, pipeline.wikipedia_titles, pipeline.trending_searches, pipeline.asked_block = orig
        analytics.rival_comments = orig_comments
        channels.CHANNELS.update(real)


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
