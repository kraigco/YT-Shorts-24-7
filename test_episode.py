import json
import shutil
import tempfile
from pathlib import Path

import episode
import pipeline
import series
import skit
from stickman import ACTIONS, FACES

ROOT = Path(__file__).resolve().parent
SKITS = skit.load_cast(ROOT / "channels" / "skits" / "cast.json")
LANTERN = {"You": skit.Member((series.HERO, "narrator.wav"))}
ARTICLE = ("The Mothman is a creature reportedly seen in Point Pleasant, West Virginia, from November 15, 1966. "
           "Reporter Mary Hyre wrote about the sightings near the TNT area.")


def lantern_season(**over) -> dict:
    """A 6-episode Lantern season with episodes 1 and 2 made, loaded with its article as load_season gives it."""
    data = {"title": "Survive the Mothman", "premise": "You spend November 1966 in Point Pleasant, by the river.",
            "episodes_planned": 6, "hero": ["You"],
            "creature": "a tall gray figure with folded wings and glowing red eyes", "source": "Mothman",
            "locations": {"TNT area": "abandoned concrete bunkers in a misty field at night",
                          "Silver Bridge": "a steel bridge over a dark river at night"},
            "arc": ["You arrive as the first reports come in.", "You search the bunkers.",
                    "The lights follow you to the bridge.", "The phone calls start.", "A stranger warns you.",
                    "The bridge."],
            "episodes": [{"n": 1, "job": "2026-11-01-survive-the-mothman-ep-1", "day_range": "Day 1-4",
                          "summary": "You arrive in Point Pleasant and hear about the red eyes."},
                         {"n": 2, "job": "2026-11-02-survive-the-mothman-ep-2", "day_range": "Day 5-11",
                          "summary": "You search the TNT area with Mary Hyre's notes. Something follows you home."}],
            "playlist_id": "", "source_text": ARTICLE}
    data.update(over)
    return data


def skit_season(**over) -> dict:
    data = {"title": "Prank War: The Thermostat", "premise": "Jake turns the heat up; Ben and Mia strike back.",
            "episodes_planned": 7, "hero": ["Jake", "Ben", "Mia"], "creature": "", "source": "",
            "locations": {"kitchen": "a small kitchen, white fridge, window over the sink"},
            "arc": [f"Day {i}: the war escalates" for i in range(1, 8)],
            "episodes": [{"n": 1, "job": "2026-11-01-prank-war-ep-1", "day_range": "Day 1-5",
                          "summary": "Jake hides the thermostat dial in the kitchen. Ben swears payback."},
                         {"n": 2, "job": "2026-11-02-prank-war-ep-2", "day_range": "Day 6-11",
                          "summary": "Ben fills the kitchen with balloons. Mia picks a side."}],
            "playlist_id": ""}
    data.update(over)
    return data


def reply(lantern: bool = True, **over) -> dict:
    """Gemini's reply for episode 3: a cold open, 5 chapters (Day 12-16) of 21 lines and a closing, about 9 minutes
    at its voices' rate (Lantern's 1,586 words at Pocket's, a third of its lines showing the red eyes; Roommate Wars'
    1,371 at Chatterbox's), that passes every check."""
    place = "TNT area" if lantern else "kitchen"

    def line(say: str, i: int = 0, **kw) -> dict:
        out = {"say": say, "face": "scared", "do": "none", "sfx": "", "where": place, "show": "", "reveal": False}
        if not lantern:
            out.update(who=("Jake", "Ben", "Mia")[i % 3], tone="normal")
        out.update(kw)
        return out
    body = (f"You keep the lantern low and walk slowly along the far edge of the {place}." if lantern else
            f"Nobody touches the balloons in this {place} again, okay, not you and not me.")  # Ep. 2's balloons
    chapters = []
    for c in range(1, 6):
        day = 11 + c
        opener = f"Day {day}. It is November 1966 and the fog comes early." if lantern else f"Prank War, Day {day}."
        chapters.append({"day": f"Day {day}", "title": f"Night {c}", "lines": (
            [line(opener, 2)] + [line(body, i, show="red eyes" if lantern and i % 3 == 0 else "") for i in range(18)]
            + [line("So that is what made the noise.", 1, face="shocked", reveal=True),
               line("But who left the door open?", 0)])})
    data = {"openings": ["one", "two", "three"], "title": "The lights over the bunkers",
            "description": "You follow the lights. Would you open the door?", "tags": ["LanternTales", "Mothman"],
            "thumb": "Red Eyes", "summary": "You follow the lights to the Silver Bridge. Someone is waiting there.",
            "locations": {place: "a place at night"}, "props": {"red eyes": "two red lights in the dark"},
            "cold_open": [line("A shape with red eyes is standing right behind you.", 0, face="shocked", do="jump",
                               sfx="sting", show="red eyes"), line("Do not turn around yet.", 1)],
            "chapters": chapters,
            "closing": [line("Subscribe, and watch Episode 4 to see if you get out.", 2)]}
    data.update(over)
    return data


def raw(lantern: bool = True, **over) -> str:
    return json.dumps(reply(lantern, **over))


def stub_facts(reply_or_error, calls: list | None = None):
    """pipeline.gemini stubbed to answer the facts prompt with reply_or_error (an exception is raised), the facts
    cache emptied; each call's (prompt, json_mode) goes in calls. Returns the real gemini to restore."""
    def gemini(prompt, json_mode=False, images=()):
        if calls is not None:
            calls.append((prompt, json_mode))
        if isinstance(reply_or_error, Exception):
            raise reply_or_error
        return reply_or_error
    orig = pipeline.gemini
    pipeline.gemini = gemini
    episode._problems.cache_clear()
    return orig


def failing(ep: dict, season: dict, n: int, seconds=None) -> list[int]:
    return [i + 1 for i, (ok, _) in enumerate(episode.episode_checks(ep, season, n, seconds)) if not ok]


def test_parse_episode_good():
    ep = episode.parse_episode("```json\n" + raw() + "\n```", "shorts", LANTERN)
    assert set(ep) == {"title", "description", "tags", "thumb", "summary", "day_range", "locations", "props",
                       "chapters", "lines"}
    assert 4 <= len(ep["chapters"]) <= 6 and ep["chapters"][0] == {"day": "DAY 12", "title": "Night 1",
                                                                    "mood": "mystery"}  # no mood given: mystery
    assert ep["day_range"] == "Day 12-16" and ep["title"] == "The lights over the bunkers"
    assert ep["summary"].startswith("You follow the lights")
    assert ep["props"] == {"red eyes": "two red lights in the dark"}
    lines = ep["lines"]
    assert len(lines) == 2 + 5 * 21 + 1
    assert all(l["face"] in FACES and l["do"] in ACTIONS for l in lines)
    assert all(l["who"] == "You" and l["narrated"] is True for l in lines)
    assert [l["chapter"] for l in lines[:3]] == [0, 0, 1] and lines[-1]["chapter"] == 6
    assert lines[0] == {"who": "You", "say": "A shape with red eyes is standing right behind you.", "face": "shocked",
                        "tone": "normal", "do": "jump", "sfx": "sting", "where": "TNT area", "show": "red eyes",
                        "reveal": False, "chapter": 0, "narrated": True}
    odd = reply()
    odd["cold_open"][1].update(who="Narrator", face="furious", do="moonwalk", sfx="airhorn", where="moon", show="x",
                               say="  i can't look.  ")
    odd["chapters"][2]["day"] = "day 14!"
    odd["chapters"][0]["mood"], odd["chapters"][1]["mood"] = "eerie", "haunted"  # a mood; one with no music
    odd["chapters"][2]["mood"] = ["tense"]  # not even a word
    odd_ep = episode.parse_episode(json.dumps(odd), "shorts", LANTERN)
    line = odd_ep["lines"][1]
    assert line == {"who": "You", "say": "I can't look.", "face": "neutral", "tone": "normal", "do": "none", "sfx": "",
                    "where": "TNT area", "show": "", "reveal": False, "chapter": 0, "narrated": True}
    assert [c["mood"] for c in odd_ep["chapters"]] == ["eerie", "mystery", "mystery", "mystery", "mystery"]
    moody = reply(lantern=False)
    moody["chapters"][0]["mood"] = "eerie"
    sk = episode.parse_episode(json.dumps(moody), "skit", SKITS)
    assert [c["mood"] for c in sk["chapters"]] == ["comedy"] * 5  # Roommate Wars is always comedy
    assert len(sk["chapters"]) == 5 and all(l["narrated"] is False for l in sk["lines"])
    assert {l["who"] for l in sk["lines"]} == {"Jake", "Ben", "Mia"}
    assert all(l["face"] in FACES and l["do"] in ACTIONS for l in sk["lines"])
    assert sk["lines"][2] == {"who": "Mia", "say": "Prank War, Day 12.", "face": "scared", "tone": "normal",
                              "do": "none", "sfx": "", "where": "kitchen", "show": "", "reveal": False, "chapter": 1,
                              "narrated": False}
    assert episode.as_skit(sk) == {"lines": sk["lines"], "locations": {"kitchen": "a place at night"},
                                   "props": sk["props"], "title": sk["title"]}


def test_parse_episode_rejects():
    def chapters(k: int) -> list:
        return reply()["chapters"][:k]
    empty_say = reply(lantern=False)
    empty_say["chapters"][1]["lines"][3]["say"] = "  "
    stranger = reply(lantern=False)
    stranger["chapters"][0]["lines"][2]["who"] = "Narrator"
    no_lines = reply()
    no_lines["chapters"][3]["lines"] = []
    no_day = reply()
    no_day["chapters"][1]["day"] = "soon"
    short = reply()
    for ch in short["chapters"]:
        ch["lines"] = ch["lines"][:2]
    cases = [(json.dumps(reply(chapters=[])), "shorts", LANTERN, "chapters"),
             (json.dumps(reply(chapters=None)), "shorts", LANTERN, "chapters"),
             (json.dumps(stranger), "skit", SKITS, "Narrator"),
             (json.dumps(empty_say), "skit", SKITS, "no words"),
             (json.dumps(no_lines), "shorts", LANTERN, "chapter 4"),
             (json.dumps(reply(chapters=chapters(3))), "shorts", LANTERN, "3 chapters"),
             (json.dumps(reply(chapters=chapters(5) + chapters(2))), "shorts", LANTERN, "7 chapters"),
             (json.dumps(no_day), "shorts", LANTERN, "chapter 2"),
             (json.dumps(reply(cold_open=[])), "shorts", LANTERN, "cold open"),
             (json.dumps(reply(closing=None)), "shorts", LANTERN, "closing"),
             (json.dumps(reply(summary=" ")), "shorts", LANTERN, "summary"),
             (json.dumps(reply(title="")), "shorts", LANTERN, "title"),
             (json.dumps(short), "shorts", LANTERN, "short"),
             (raw(), "shorts", SKITS, "You"),  # Lantern's lines are "You"'s: a cast without them can't voice it
             ("not json", "shorts", LANTERN, ""), ("[]", "shorts", LANTERN, "")]
    for text, kind, cast, why in cases:
        try:
            episode.parse_episode(text, kind, cast)
            assert False, why
        except ValueError as e:
            assert why in str(e), (why, str(e))

    orig = pipeline.gemini
    replies, asked = [], []
    try:
        pipeline.gemini = lambda prompt, json_mode=False, images=(), timeout=60: (
            asked.append(json_mode) or replies.pop(0))
        replies[:] = [json.dumps(reply(chapters=chapters(3))), raw()]
        ep = episode.write_episode(lantern_season(), 3, LANTERN, "shorts")
        assert ep == episode.parse_episode(raw(), "shorts", LANTERN) and asked == [True, True]  # the second reply
        replies[:] = ["not json", "still not json"]
        try:
            episode.write_episode(lantern_season(), 3, LANTERN, "shorts")
            assert False, "two broken replies"
        except ValueError:
            pass
        replies[:] = ["{}", "{}"]
        try:
            episode.rework_episode(ep, lantern_season(), 3, LANTERN, "shorts", ["Hook: fix it"])
            assert False, "two broken reworks"
        except ValueError:
            pass
        asked.clear()
        for season, n in ((lantern_season(source_text=""), 3), (lantern_season(), 7)):
            try:
                episode.write_episode(season, n, LANTERN, "shorts")  # no article, or past the season's end
                assert False, n
            except ValueError:
                pass
        assert asked == []  # refused before asking Gemini
    finally:
        pipeline.gemini = orig


def test_episode_checks():
    calls = []
    orig = stub_facts('{"problems": []}', calls)
    try:
        season = lantern_season()
        ep = episode.parse_episode(raw(), "shorts", LANTERN)
        checks = episode.episode_checks(ep, season, 3)
        assert len(checks) == 11 and all(ok for ok, _ in checks), checks
        assert "TNT" in checks[2][1]  # what it picked up from episode 2
        prompt, json_mode = calls[0]
        assert json_mode and ARTICLE in prompt and "Survive the Mothman" in prompt and "November 1966" in prompt
        assert "red eyes is standing right behind you" in prompt and "Subscribe" in prompt
        assert "living the" in prompt and "no claim" in prompt  # "you" living the legend is allowed
        assert "7 words" not in prompt and "reveal" not in prompt  # no Shorts rules
        episode.episode_checks(ep, season, 3)
        assert len(calls) == 1  # the same words: no second Gemini call
        n_lines = len(ep["lines"])
        assert failing(ep, season, 3, [(540 - skit.GAP * (n_lines - 1)) / n_lines] * n_lines) == []

        def mutated(fn, base: dict = ep) -> dict:
            out = json.loads(json.dumps(base))
            fn(out)
            return out
        neutral = mutated(lambda e: e["lines"][0].update(face="neutral"))
        assert failing(neutral, season, 3) == [1]
        still = mutated(lambda e: e["lines"][0].update(do="none"))
        assert failing(still, season, 3) == [1]
        slow = [12.0] + [(540 - 12 - skit.GAP * (n_lines - 1)) / (n_lines - 1)] * (n_lines - 1)
        assert failing(ep, season, 3, slow) == [1]  # the hook isn't heard within 10 s

        def end_on_reveal(e):  # chapter 2's last line, its question, goes: it ends on its reveal
            last = max(i for i, l in enumerate(e["lines"]) if l["chapter"] == 2)
            del e["lines"][last]
        assert failing(mutated(end_on_reveal), season, 3) == [2]

        def end_on_asking_reveal(e):
            end_on_reveal(e)
            for l in e["lines"]:
                if l["reveal"]:
                    l["say"] = "Is that what made the noise?"
        assert failing(mutated(end_on_asking_reveal), season, 3) == []
        unmarked = mutated(lambda e: [l.update(reveal=False) for l in e["lines"]])  # every reveal left false
        assert failing(unmarked, season, 3) == [2]
        assert "chapter 1 (DAY 12) marks no reveal" in episode.episode_checks(unmarked, season, 3)[1][1]
        one = mutated(lambda e: [l.update(reveal=False) for l in e["lines"] if l["chapter"] == 4])
        assert "chapter 4 (DAY 15) marks no reveal" in episode.episode_checks(one, season, 3)[1][1]

        def forget(e):
            for l in e["lines"]:
                l["say"] = l["say"].replace("TNT area", "old road")
        lost = mutated(forget)
        assert failing(lost, season, 3) == [3]
        assert "TNT area" in episode.episode_checks(lost, season, 3)[2][1]  # names what to pick up
        assert episode.episode_checks(lost, season, 1)[2][0] is True  # episode 1: nothing to pick up
        assert failing(lost, lantern_season(episodes=[]), 3) == []  # no summary to pick up from

        assert failing(ep, season, 3, [(300 - skit.GAP * (n_lines - 1)) / n_lines] * n_lines) == [4]
        assert failing(ep, season, 3, [(620 - skit.GAP * (n_lines - 1)) / n_lines] * n_lines) == [4]

        assert failing(mutated(lambda e: e["lines"][-1].update(say="Subscribe to see if you get out.")), season,
                       3) == [5]
        assert failing(mutated(lambda e: e["lines"][-1].update(say="Watch Episode 4 to see if you get out.")), season,
                       3) == [5]
        assert failing(mutated(lambda e: e["lines"][-1].update(say="Follow and subscribe for Ep. 4.")), season,
                       3) == [5]
        assert failing(mutated(lambda e: e["lines"][-1].update(say="Subscribe, then watch Ep. 4.")), season, 3) == []

        assert failing(mutated(lambda e: e["lines"][5].update(say=e["lines"][5]["say"] + " A corpse.")), season,
                       3) == [6]
        assert "corpse" in episode.episode_checks(mutated(lambda e: e.update(title="The corpse")), season, 3)[5][1]

        finale = lantern_season(episodes_planned=3, arc=season["arc"][:3])
        last_ep = mutated(lambda e: e["lines"][-1].update(say="Subscribe for the next season."))
        assert failing(last_ep, finale, 3) == []
        assert failing(ep, finale, 3) == [5]  # a finale promises no Episode 4
        assert failing(last_ep, season, 3) == [5]
        assert failing(mutated(end_on_reveal, last_ep), finale, 3) == [2]  # a middle chapter still needs one

        def last_on_reveal(e):
            last = max(i for i, l in enumerate(e["lines"]) if l["chapter"] == 5)
            del e["lines"][last]
        assert failing(mutated(last_on_reveal, last_ep), finale, 3) == []  # the finale's last chapter closes the arc
        assert failing(mutated(last_on_reveal), season, 3) == [2]

        stub_facts(json.dumps({"problems": [{"claim": "It is November 1966",
                                             "fix": "the sightings began on November 15, 1966"},
                                            {"claim": "the fog", "fix": "cut it"}]}))
        checks = episode.episode_checks(ep, season, 3)
        assert [i + 1 for i, (ok, _) in enumerate(checks) if not ok] == [11]  # the facts, always last
        # the note rework gets: the first claim and its fix
        assert "“It is November 1966”: the sightings began on November 15, 1966" in checks[10][1]

        calls.clear()
        stub_facts(pipeline.QuotaError("Gemini free-tier quota hit"), calls)
        for _ in range(2):
            checks = episode.episode_checks(ep, season, 3)
            assert [i + 1 for i, (ok, _) in enumerate(checks) if not ok] == [11]
            assert "couldn't be checked" in checks[10][1]
        assert len(calls) == 2  # never cached: the next look asks again
        for broken in ('{"problems": [{"claim": "Nov', '{"verdict": "fine"}', '{"problems": "none"}', "[]"):
            stub_facts(broken)  # cut off, or not the shape asked for
            assert "couldn't be checked" in episode.episode_checks(ep, season, 3)[10][1], broken
        stub_facts("```json\n{\"problems\": []}\n```")
        assert failing(ep, season, 3) == []  # a fenced verdict reads the same

        no_article = episode.episode_checks(ep, lantern_season(source_text=""), 3)
        assert [ok for ok, _ in no_article][10] is False and "source.txt" in no_article[10][1]

        calls.clear()
        stub_facts(ZeroDivisionError(), calls)  # skits have no article: never asked
        sk = episode.parse_episode(raw(lantern=False), "skit", SKITS)
        checks = episode.episode_checks(sk, skit_season(), 3)
        assert len(checks) == 8 and all(ok for ok, _ in checks), checks  # no tragedy list, props share or facts
        assert calls == []
    finally:
        pipeline.gemini = orig
        episode._problems.cache_clear()


def test_episode_story_checks():
    # Task 12's rulings: no real tragedy (an episode-only word list, AD_RISK left to the Shorts), days that only go
    # forward, a title in normal capitals, and on Lantern a prop on at least a quarter of the lines.
    orig = stub_facts('{"problems": []}')
    try:
        season, ep = lantern_season(), episode.parse_episode(raw(), "shorts", LANTERN)

        def mutated(fn) -> dict:
            out = json.loads(json.dumps(ep))
            fn(out)
            return out
        assert failing(ep, season, 3) == []
        bridge = mutated(lambda e: e["lines"][5].update(say="The Silver Bridge collapsed into the river that night."))
        assert failing(bridge, season, 3) == [7]
        assert "collapsed" in episode.episode_checks(bridge, season, 3)[6][1]
        for word in ("died", "Deaths", "dead", "victims", "killed", "collapse", "disaster", "tragedy", "drowned",
                     "crash", "crashed"):
            assert failing(mutated(lambda e: e.update(description=f"Who {word}?")), season, 3) == [7], word
        assert not pipeline.ad_flags("The bridge collapsed and people died.")  # the Shorts' list is unchanged
        assert failing(mutated(lambda e: e["chapters"][2].update(day="DAY 13")), season, 3) == [8]  # 12, 13, 13
        backward = mutated(lambda e: e["chapters"][4].update(day="DAY 9"))
        assert failing(backward, season, 3) == [8] and "chapter 5 is DAY 9" in episode.episode_checks(
            backward, season, 3)[7][1]
        assert failing(mutated(lambda e: e.update(title="THE WINGED SHADOW OF TNT AREA")), season, 3) == [9]
        assert failing(mutated(lambda e: e.update(title="The winged shadow of the TNT area")), season, 3) == []
        few = mutated(lambda e: [l.update(show="") for l in e["lines"][27:]])  # 8 of 108 left
        assert failing(few, season, 3) == [10] and "7%" in episode.episode_checks(few, season, 3)[9][1]
        sk = episode.parse_episode(raw(lantern=False), "skit", SKITS)  # Roommate Wars has no props share
        assert all(ok for ok, _ in episode.episode_checks(sk, skit_season(), 3)) and not any(
            l["show"] for l in sk["lines"][1:])
        assert "disaster" in series.LANTERN_SAFE and "tragedy" in series.LANTERN_IDEAS
        for word in ("death", "die", "dies", "dying", "perished", "fatal", "toll"):  # the final review's additions
            assert failing(mutated(lambda e: e.update(description=f"Who {word}?")), season, 3) == [7], word
        # what is uploaded is checked too: a chapter title or a tag
        assert failing(mutated(lambda e: e["chapters"][1].update(title="The collapse")), season, 3) == [7]
        assert failing(mutated(lambda e: e.update(tags=["LanternTales", "murder"])), season, 3) == [6]
        joke = json.loads(json.dumps(sk))
        joke["lines"][4]["say"] = "Okay, you totally killed it with that dead fish prank."
        assert all(ok for ok, _ in episode.episode_checks(joke, skit_season(), 3))  # Roommate Wars: comedy, not tragedy
        # the days go on from the episode before: Ep. 2 ended on Day 11, so Ep. 3 can't start on Day 11
        early = mutated(lambda e: [c.update(day=f"DAY {10 + k}") for k, c in enumerate(e["chapters"], 1)])
        assert failing(early, season, 3) == [8] and "not after Day 11" in episode.episode_checks(early, season, 3)[7][1]
        assert failing(early, lantern_season(episodes=[]), 3) == []  # nothing before it
    finally:
        pipeline.gemini = orig
        episode._problems.cache_clear()


def test_continuity_counts_only_whats_new():
    # The last episode's summary counts only for what it brings in: names the title, premise, arc, hero or an earlier
    # summary already has come back anyway. With nothing new, its content words, never a pass on nothing.
    orig = stub_facts('{"problems": []}')
    try:
        ep = episode.parse_episode(raw(), "shorts", LANTERN)
        first = "You arrive in Point Pleasant and see the bunkers."
        last = "Point Pleasant goes quiet. The Mothman returns."
        old_news = lantern_season(episodes=[{"n": 1, "job": "j1", "day_range": "Day 1-4", "summary": first},
                                            {"n": 2, "job": "j2", "day_range": "Day 5-11", "summary": last}])
        names = episode._names(old_news["episodes"][1], old_news)  # Point Pleasant, Mothman: known already
        assert [w for w, _ in names] == ["quiet", "returns"]  # so its content words, less the season-wide ones
        check = episode.episode_checks(ep, old_news, 3)[2]
        assert not check[0] and "nothing from Ep. 2 comes back" in check[1], check
        news = "Point Pleasant goes quiet. You get a call from Mary Hyre."
        new = lantern_season(episodes=[old_news["episodes"][0], {**old_news["episodes"][1], "summary": news}])
        assert [w for w, _ in episode._names(new["episodes"][1], new)] == ["Mary", "Hyre"]
        # every content word known already: all of them count, rather than none
        known = lantern_season(episodes=[old_news["episodes"][0], {**old_news["episodes"][1],
                                                                  "summary": "Point Pleasant and the bunkers."}])
        assert [w for w, _ in episode._names(known["episodes"][1], known)] == ["point", "pleasant", "bunkers"]
        # a summary naming nothing at all fails: never a pass on nothing
        bare = lantern_season(episodes=[old_news["episodes"][0], {**old_news["episodes"][1], "summary": "It ends."}])
        check = episode.episode_checks(ep, bare, 3)[2]
        assert check == (False, "Continuity: Ep. 2's summary names nothing this one can pick up; write the next "
                                "episode from one that names who and where"), check
    finally:
        pipeline.gemini = orig
        episode._problems.cache_clear()


def test_facts_call_finds_tragedies():
    # The one facts request also lists the words that tell a real tragedy, and reads the uploaded text with the lines.
    calls = []
    orig = stub_facts(json.dumps({"problems": [], "tragedies": ["the bridge gave way under the cars"]}), calls)
    try:
        ep = episode.parse_episode(raw(), "shorts", LANTERN)
        facts = episode.episode_checks(ep, lantern_season(), 3)[-1]
        assert not facts[0] and "real death or disaster" in facts[1] and "the bridge gave way" in facts[1], facts
        assert len(calls) == 1 and '"tragedies": [' in calls[0][0]  # asked in the same request
        assert "Title: The lights over the bunkers" in calls[0][0] and "Tags: LanternTales, Mothman" in calls[0][0]
        assert "Chapters: Night 1; Night 2" in calls[0][0] and "red eyes is standing right behind you" in calls[0][0]
        stub_facts('{"problems": []}')  # an older reply's shape, no tragedies: a pass
        assert episode.episode_checks(ep, lantern_season(), 3)[-1][0]
    finally:
        pipeline.gemini = orig
        episode._problems.cache_clear()


def test_words_per_second():
    # The estimates and the prompt's word range at the rate of the engine that voices the episode: Pocket's measured
    # 3.1 for Lantern always, and for Roommate Wars when SKIT_VOICE_ENGINE is pocket; Chatterbox's 2.6.
    import types, voices
    orig = voices.ENGINE
    try:
        voices.ENGINE = types.SimpleNamespace(name="chatterbox")
        assert episode.words_per_second(True) == 3.1 and episode.words_per_second(False) == skit.WORDS_PER_SECOND
        assert episode.word_range(3.1) == (1500, 1800) and episode.word_range(2.6) == (1300, 1500)
        voices.ENGINE = types.SimpleNamespace(name="pocket")
        assert episode.words_per_second(False) == 3.1
        voices.ENGINE = types.SimpleNamespace(name="chatterbox")
        ep = episode.parse_episode(raw(), "shorts", LANTERN)  # 1,586 words: 8:47 at Pocket's, never 2.6's 10:26
        length = episode.episode_checks(ep, lantern_season(source=""), 3)[3]
        assert length[0] and length[1].startswith("Length: 8:47"), length
        sk = episode.parse_episode(raw(lantern=False), "skit", SKITS)  # 1,371 words at Chatterbox's: 9:03
        assert episode.episode_checks(sk, skit_season(), 3)[3][1].startswith("Length: 9:03")
        short = json.loads(json.dumps(sk))
        short["lines"] = short["lines"][:60]
        assert "1,300 to 1,500 words" in episode.episode_checks(short, skit_season(), 3)[3][1]
    finally:
        voices.ENGINE = orig


def test_episode_prompt():
    tmp = Path(tempfile.mkdtemp())
    orig_gemini, orig_jobs = pipeline.gemini, pipeline.JOBS
    prompts = []
    try:
        pipeline.JOBS = tmp
        season = lantern_season()
        for e, opener in zip(season["episodes"], ("The radio in the truck says your name.",
                                                   "Something knocks on the bunker door from inside.")):
            (tmp / e["job"]).mkdir()
            ep = episode.parse_episode(raw(cold_open=[{"say": opener, "face": "shocked", "do": "jump"}]), "shorts",
                                       LANTERN)
            (tmp / e["job"] / episode.SCRIPT).write_text(json.dumps(ep), encoding="utf-8")
        waits = []  # an episode's reply is ~27k tokens with Flash's thinking: minutes, past Gemini's usual 60 s
        pipeline.gemini = lambda prompt, json_mode=False, images=(), timeout=60: prompts.append(prompt) or waits.append(
            timeout) or raw()
        episode.write_episode(season, 3, LANTERN, "shorts")
        assert waits == [episode.WRITE_S] and episode.WRITE_S >= 240
        prompt = prompts[0]
        assert season["premise"] in prompt and "Survive the Mothman" in prompt
        assert all(e["summary"] in prompt for e in season["episodes"])
        assert "The lights follow you to the bridge." in prompt  # this episode's arc line
        assert "The phone calls start." in prompt  # the next one's, to lead into
        assert "The radio in the truck says your name." in prompt and "knocks on the bunker door" in prompt
        assert "1,500 to 1,800" in prompt and "8 to 10 minute" in prompt and "Episode 4" in prompt  # Pocket's rate
        assert "never the same day twice" in prompt and "one line in four shows a prop" in prompt
        assert "Never a real death, disaster or tragedy, even when the article tells one" in prompt
        assert "A death the article gives" not in prompt and "never a word in all caps" in prompt
        assert "Day 12" in prompt and ARTICLE in prompt and season["creature"] in prompt
        assert "TNT area: abandoned concrete bunkers" in prompt  # the season's places, to reuse
        assert series.LANTERN_SAFE in prompt and "corpse" in prompt  # the ad bans
        assert '"you"' in prompt and "never stated as history" in prompt
        assert '"mood": "..."' in prompt and all(m in prompt for m in pipeline.MOODS)  # each chapter's music
        shapes = [h for h in episode.LANTERN_HOOKS if h in prompt]
        assert len(shapes) == 1 and not any(h in prompt for h in pipeline.HOOKS)  # mid-action, never the Shorts'
        episode.write_episode(season, 2, LANTERN, "shorts")
        assert shapes[0] not in prompts[1]  # the next episode opens another way

        ep = episode.parse_episode(raw(), "shorts", LANTERN)
        pipeline.gemini = lambda prompt, json_mode=False, images=(), timeout=60: prompts.append(prompt) or waits.append(
            timeout) or raw(title="Reworked")
        assert episode.rework_episode(ep, season, 3, LANTERN, "shorts", ["Hook: line 1 has a neutral face",
                                                                        "Length: 5:00"])["title"] == "Reworked"
        assert prompts[-1].startswith(prompts[0]) and waits[-1] == episode.WRITE_S  # the same brief, notes, draft
        assert "- Hook: line 1 has a neutral face\n- Length: 5:00" in prompts[-1]
        draft = json.loads(prompts[-1].rsplit("Draft:\n", 1)[1])
        assert draft["chapters"][0]["day"] == "DAY 12" and len(draft["chapters"][0]["lines"]) == 21
        assert draft["cold_open"][0]["say"] == ep["lines"][0]["say"] and len(draft["closing"]) == 1
        assert episode.parse_episode(json.dumps(draft), "shorts", LANTERN) == ep  # the draft parses back as it was

        prompts.clear()
        pipeline.gemini = lambda prompt, json_mode=False, images=(), timeout=60: prompts.append(prompt) or raw(lantern=False)
        episode.write_episode(skit_season(episodes=[]), 1, SKITS, "skit")
        prompt = prompts[0]
        assert "Prank War, Day" in prompt and "Day 1" in prompt and "(none yet)" in prompt
        assert "1,300 to 1,500" in prompt and "one line in four" not in prompt  # Chatterbox's rate; no props rule
        assert '"mood"' not in prompt  # always comedy
        assert all(f"- {name}: {SKITS[name].role}" in prompt for name in ("Jake", "Ben", "Mia"))
        assert "Mr. Grumble" not in prompt  # not on screen this season
        assert series.SKIT_SAFE in prompt and "Wikipedia" not in prompt and "RoommateWars" in prompt
        assert len([h for h in episode.SKIT_HOOKS if h in prompt]) == 1
        assert all(h not in prompt for h in pipeline.HOOKS)
    finally:
        pipeline.gemini, pipeline.JOBS = orig_gemini, orig_jobs
        shutil.rmtree(tmp, ignore_errors=True)


def test_load_season():
    tmp = Path(tempfile.mkdtemp())
    try:
        data = lantern_season()
        del data["source_text"]
        series.save(tmp / "mothman", data)
        (tmp / "mothman" / "source.txt").write_text(ARTICLE, encoding="utf-8")
        season = episode.load_season(tmp / "mothman")
        assert season["source_text"] == ARTICLE and season["title"] == "Survive the Mothman"
        series.save(tmp / "war", skit_season())
        assert episode.load_season(tmp / "war")["source_text"] == ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
