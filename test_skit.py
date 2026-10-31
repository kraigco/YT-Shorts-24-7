import json
from pathlib import Path

import pipeline
import skit

ROOT = Path(__file__).resolve().parent
CAST = skit.load_cast(ROOT / "channels" / "skits" / "cast.json")


def good() -> tuple[dict, list[float]]:
    """A 14-line skit that passes every check, with per-line seconds totalling 22 s: each line plus its gap is 1.58 s,
    every line has a new speaker, and the reveal (line 12) starts at 79%. Line 1 jumps with a sound and shows the
    hook sight, the reveal the twist."""
    says = ["Why is the fridge SCREAMING?", "No idea. Maybe it's hungry.", "Fridges don't get hungry, Jake.",
            "This one does. Open it.", "Okay. Opening it.", "It's screaming LOUDER!", "Say something nice to it.",
            "Nice fridge. Good fridge.", "Now it's crying.", "Ben. What did you do?", "Nothing! I swear!",
            "Relax. I swapped your ringtone.", "Wait. I'm the fridge?", "Subscribe, or Mia pranks YOU next!"]
    faces = ["shocked", "smug", "angry", "laughing", "scared", "shocked", "smug", "scared", "shocked", "angry",
             "scared", "smug", "shocked", "laughing"]
    lines = [{"who": "Jake" if i % 2 else "Ben", "say": s, "face": f, "tone": "normal", "do": "none", "sfx": "",
              "where": "kitchen", "show": "", "reveal": i == 11} for i, (s, f) in enumerate(zip(says, faces))]
    lines[11]["who"] = "Mia"
    lines[0]["show"], lines[11]["show"] = "glowing fridge", "swapped ringtone"
    lines[0]["do"], lines[0]["sfx"] = "jump", "sting"
    sk = {"title": "The fridge that screamed", "description": "", "tags": [], "thumb": "Why Is It Screaming",
          "locations": {"kitchen": "small kitchen"},
          "props": {"glowing fridge": "close-up of a closed white fridge, a faint glow along its door seal",
                    "swapped ringtone": "close-up of a phone on a kitchen counter, its screen lit"},
          "reveal_key": "swapped ringtone", "lines": lines}
    return sk, [(22 - 13 * skit.GAP) / 14] * 14


def failing(sk: dict, seconds: list[float] | None) -> list[int]:
    return [i + 1 for i, (ok, _) in enumerate(skit.skit_checks(sk, seconds)) if not ok]


def test_parse_fills_defaults():
    raw = """```json
{"title": "T", "locations": {"kitchen": "a kitchen", "hall": "a hall"}, "reveal_key": "ringtone",
 "lines": [{"who": "Jake", "say": "Hi.", "face": "furious", "do": "moonwalk", "sfx": "airhorn", "where": "moon"},
           {"who": "Mia", "say": "Bye.", "face": "smug", "do": "point", "sfx": "bonk", "where": "hall", "reveal": true}]}
```"""
    sk = skit.parse_skit(raw, CAST)
    assert sk["lines"][0] == {"who": "Jake", "say": "Hi.", "face": "neutral", "tone": "normal", "do": "none",
                              "sfx": "", "where": "kitchen", "show": "", "reveal": False}
    assert sk["lines"][1] == {"who": "Mia", "say": "Bye.", "face": "smug", "tone": "normal", "do": "point",
                              "sfx": "bonk", "where": "hall", "show": "", "reveal": True}
    assert sk["title"] == "T" and sk["description"] == "" and sk["tags"] == [] and sk["thumb"] == ""
    bare = skit.parse_skit('{"title": "T", "lines": [{"who": "Ben", "say": "Hm."}]}', CAST)  # no locations at all
    assert bare["locations"] == {} and bare["lines"][0]["where"] == "" and bare["reveal_key"] == ""
    assert bare["props"] == {} and bare["lines"][0]["show"] == ""
    for broken in ('{"title": "T", "lines": []}', '{"lines": [{"who": "Ben", "say": "Hm."}]}', "[]", "not json",
                   '{"title": "T", "lines": [{"who": "Ben", "say": " "}]}'):
        try:
            skit.parse_skit(broken, CAST)
            assert False, broken
        except ValueError:
            pass


def test_parse_rejects_unknown_speaker():
    try:
        skit.parse_skit('{"title": "T", "lines": [{"who": "Jake", "say": "Hi."}, {"who": "Narrator", "say": "Later."}]}',
                        CAST)
        assert False
    except ValueError as e:
        assert "Narrator" in str(e)


def test_checks_pass_on_a_good_skit():
    sk, seconds = good()
    checks = skit.skit_checks(sk, seconds)
    assert len(checks) == 8 and all(ok for ok, _ in checks), checks
    assert skit.estimate_seconds("Hi.") == 0.8 and skit.estimate_seconds(" ".join(["w"] * 13)) == 5.0
    assert len(skit.skit_checks(sk)) == 8  # estimated seconds when none are given


def test_each_check_fails_on_its_break():
    sk, seconds = good()
    sk["lines"][0]["say"] = "Why is the fridge in our kitchen screaming at me tonight?"  # 11 words
    assert failing(sk, seconds) == [1]
    sk, seconds = good()
    sk["lines"][0]["face"] = "neutral"
    assert failing(sk, seconds) == [1]
    sk, seconds = good()
    sk["lines"][11]["reveal"], sk["lines"][7]["reveal"] = False, True  # starts at 50%, and shows nothing
    assert failing(sk, seconds) == [2, 6]
    sk, seconds = good()
    sk["lines"][0]["say"] = "Why is my RINGTONE screaming?"  # gives the reveal away
    assert failing(sk, seconds) == [2]
    sk, seconds = good()
    sk["reveal_key"] = "the ringtone"  # filler words in the key don't count as a spoiler
    assert failing(sk, seconds) == []
    sk, seconds = good()
    sk["lines"][13]["say"], sk["lines"][5]["say"] = "Wait, Mia pranks too?", "Subscribe! It's LOUDER!"
    assert failing(sk, seconds) == [3]
    sk, seconds = good()
    seconds[5] = 3.5  # one long line
    assert failing(sk, seconds) == [4]
    sk, seconds = good()
    sk["lines"][5].update(who="Ben", face="scared")  # same speaker and face as the line before: no change for 5.7 s
    assert failing(sk, seconds) == [4]
    sk["lines"][5]["do"] = "shake"  # an action is a change
    assert failing(sk, seconds) == []
    sk, seconds = good()
    assert failing(sk, [(32 - 13 * skit.GAP) / 14] * 14) == [5]  # most viewers are gone by 10 s: 15 to 25 s
    assert skit.skit_checks(sk, [(32 - 13 * skit.GAP) / 14] * 14)[4][1] == "Length: 32 s; aim for 15 to 25 s"
    assert failing(sk, [(12 - 13 * skit.GAP) / 14] * 14) == [5]
    assert failing(sk, [4.3] * 14) == [4, 5]  # 62 s


def test_cold_open_shows_the_hook_sight():
    sk, seconds = good()
    assert skit.skit_checks(sk, seconds)[0][1] == "Cold open: 5 words, shocked face, shows “glowing fridge”"
    sk["lines"][0]["show"] = ""
    assert failing(sk, seconds) == [1]
    assert skit.skit_checks(sk, seconds)[0][1] == ("Cold open: line 1 shows nothing; show the strange sight it is "
                                                   "shocked about (a prop), without the twist")
    sk, seconds = good()
    sk["props"]["glowing fridge"] += ", a phone ringtone playing inside"  # the picture's prompt gives it away
    assert failing(sk, seconds) == [1]
    assert skit.skit_checks(sk, seconds)[0][1] == (
        "Cold open: line 1's picture gives the twist away (“ringtone” in the hook sight's name or prompt); rename or "
        "redraw it for how it looks, or make reveal_key the twist, not the thing shown")
    sk, seconds = good()
    sk["lines"][0]["show"] = "swapped ringtone"  # so does the twist's own prop, by name
    assert failing(sk, seconds) == [1]
    assert "(“swapped” in" in skit.skit_checks(sk, seconds)[0][1]


def test_cold_open_moves_with_a_sound():
    # Half the viewers of a Reel that opened on a still, talking stickman were gone by 0:05: the first second moves.
    sk, seconds = good()
    sk["lines"][0]["do"] = "none"
    assert failing(sk, seconds) == [1]
    assert skit.skit_checks(sk, seconds)[0][1] == ("Cold open: line 1 stands still or is silent; give it an action "
                                                   "(jump, fall, shake, hands_up) and a sound effect")
    sk, seconds = good()
    sk["lines"][0]["sfx"] = ""
    assert failing(sk, seconds) == [1]


def test_props_shown_check():
    sk, seconds = good()
    assert skit.skit_checks(sk, seconds)[5] == (True, "Shows the prank: 2 of 14 lines show its props, the reveal "
                                                      "included")
    sk["lines"][11]["show"] = ""
    assert failing(sk, seconds) == [6]
    assert skit.skit_checks(sk, seconds)[5][1] == ("Props: the reveal shows nothing; add the twist as a prop and show "
                                                   "it on the reveal line, and show each thing a line names")
    sk["lines"][0]["show"] = ""
    assert failing(sk, seconds) == [1, 6] and "no line shows the prank" in skit.skit_checks(sk, seconds)[5][1]
    sk, seconds = good()
    del sk["props"]
    for l in sk["lines"]:
        del l["show"]
    assert failing(sk, seconds) == [1, 6]  # a skit saved before props


def test_no_one_says_their_own_name():
    sk, seconds = good()
    assert skit.skit_checks(sk, seconds)[6] == (True, "No one says their own name")
    sk["lines"][0]["say"] = "Ben, why is the floor crunching?"
    assert failing(sk, seconds) == [7]
    assert skit.skit_checks(sk, seconds)[6][1] == ("Line 1: Ben says their own name; give the line to someone else or "
                                                   "drop the name")
    sk["lines"][0]["say"] = "Why is ben's bench crunching?"  # any case; "bench" alone is no name
    assert failing(sk, seconds) == [7]
    sk["lines"][0]["say"] = "Why is the bench crunching?"
    assert failing(sk, seconds) == []
    sk["lines"][3].update(who="Mr. Grumble", say="Grumble says open it.")
    assert failing(sk, seconds) == [7] and skit.skit_checks(sk, seconds)[6][1].startswith("Line 4: Mr. Grumble says")
    sk["lines"][3]["say"] = "Mr. Jake, open it."  # "Mr." is a title, not his name
    assert failing(sk, seconds) == []


def test_present():
    lines = [{"who": w, "do": do} for w, do in (("Ben", "none"), ("Mia", "none"), ("Jake", "walk_in"),
                                                ("Jake", "walk_out"), ("Ben", "none"), ("Jake", "shrug"))]
    assert skit.present({"lines": lines}) == [{"Ben", "Mia"}, {"Ben", "Mia"}, {"Ben", "Mia", "Jake"},
                                              {"Ben", "Mia", "Jake"}, {"Ben", "Mia"}, {"Ben", "Mia", "Jake"}]


def test_aim_check():
    sk, seconds = good()
    assert skit.skit_checks(sk, seconds)[7] == (True, "Every action has something to act on")
    sk["lines"][4]["do"] = "pull"
    assert failing(sk, seconds) == [8]
    assert skit.skit_checks(sk, seconds)[7][1] == ("Line 5: Ben does pull at nothing we can see; show the thing as a "
                                                   "prop on that line, or pick another action")
    sk["lines"][4]["show"] = "glowing fridge"
    sk["lines"][2]["do"] = "point"  # at Jake, who is here
    assert failing(sk, seconds) == []
    sk, seconds = good()
    sk["lines"][1]["do"] = sk["lines"][11]["do"] = "walk_in"  # Ben is alone on line 1
    sk["lines"][0]["do"] = "point"  # at the prop it shows
    assert failing(sk, seconds) == []
    sk["lines"][0]["show"] = ""
    assert failing(sk, seconds) == [1, 8]
    assert skit.skit_checks(sk, seconds)[7][1] == ("Line 1: Ben points at no one; show the prop or bring someone in "
                                                   "first")
    sk, seconds = good()
    sk["lines"][2]["do"] = "walk_in"
    assert failing(sk, seconds) == [8]
    assert skit.skit_checks(sk, seconds)[7][1] == ("Line 3: Ben walks in but is already here; walk_in only when "
                                                   "someone arrives")
    sk["lines"][2]["do"], sk["lines"][1]["do"], sk["lines"][3]["do"] = "none", "walk_out", "walk_in"  # back again
    assert failing(sk, seconds) == []


def test_parse_guesses_show():
    """Before the reveal a line naming the doorway shows the doorway that isn't the twist, nor a prop with a reveal_key
    word; a cast name in a prop never matches; Gemini's own show stays; after the reveal the twist is fair game."""
    twist = "plastic wrap in the doorway"
    says = [("Ben", "Why is the doorway shiny?", ""), ("Jake", "Ben, come here.", ""), ("Jake", "Wrap? What wrap?", ""),
            ("Ben", "This doorway hates me.", "doorway wrap roll"), ("Mia", "I wrapped it.", twist),
            ("Ben", "That doorway got me.", "")]
    raw = json.dumps({"title": "T", "reveal_key": "plastic wrap", "lines": [
        {"who": w, "say": s, "show": show, "reveal": w == "Mia"} for w, s, show in says],
        "props": {twist: "a", "doorway wrap roll": "b", "Ben's shiny doorway": "c"}})
    assert [l["show"] for l in skit.parse_skit(raw, CAST)["lines"]] == [
        "Ben's shiny doorway", "", "", "doorway wrap roll", twist, twist]
    # the fixture's order, hook sight first: a reveal Gemini left bare gets the twist it names, never the mystery,
    # and one naming no twist stays bare so the props check still flags it
    for say, want in (("He stretched plastic wrap over the doorway.", twist), ("It was me, shiny boy.", "")):
        raw = json.dumps({"title": "T", "reveal_key": "plastic wrap", "props": {"shiny doorway": "a", twist: "b"},
                          "lines": [{"who": "Ben", "say": "Why is the doorway shiny?", "show": "shiny doorway"},
                                    {"who": "Mia", "say": say, "reveal": True}]})
        assert skit.parse_skit(raw, CAST)["lines"][1]["show"] == want, say
    # whole words of 4+ letters, plural or not: "can" is no "can't", "fan" no "fantastic"
    raw = json.dumps({"title": "T", "props": {"soda can": "a", "desk fan": "b"}, "lines": [
        {"who": "Jake", "say": s} for s in ("Can you even read?", "I can't believe this.", "Fantastic.",
                                           "The sodas are gone.", "Who moved my desk?")]})
    assert [l["show"] for l in skit.parse_skit(raw, CAST)["lines"]] == ["", "", "", "soda can", "desk fan"]


def test_parse_keeps_props_and_show():
    raw = json.dumps({"title": "T", "props": {"glued stapler": "a stapler", "wrap": 5, "c": "x", "d": "y"},
                      "lines": [{"who": "Ben", "say": "a", "show": "glued stapler"}, {"who": "Ben", "say": "b",
                                "show": "d"}, {"who": "Ben", "say": "c", "show": 3}, {"who": "Ben", "say": "d"}]})
    sk = skit.parse_skit(raw, CAST)
    assert sk["props"] == {"glued stapler": "a stapler", "wrap": "5", "c": "x"}  # 3 at most
    assert [l["show"] for l in sk["lines"]] == ["glued stapler", "", "", ""]
    raw = json.dumps({"title": "T", "props": ["glued stapler"], "lines": [{"who": "Ben", "say": "a"}]})
    assert skit.parse_skit(raw, CAST)["props"] == {}


def test_parse_tidies_say():
    says = ["i taped bubble wrap under it.", "wait, i'm the fridge? i'll, i've, i'd...", "...okay, my iPhone's fine",
            "OK, it's the wifi", "3 hours, i think"]
    raw = json.dumps({"title": "T", "lines": [{"who": "Ben", "say": s} for s in says]})
    assert [l["say"] for l in skit.parse_skit(raw, CAST)["lines"]] == [
        "I taped bubble wrap under it.", "Wait, I'm the fridge? I'll, I've, I'd...", "...Okay, my iPhone's fine",
        "OK, it's the wifi", "3 hours, I think"]


def test_write_skit_uses_gemini():
    sk = skit.parse_skit(json.dumps(good()[0]), CAST)  # as parse_skit leaves it, the lines that name the fridge show it
    asked = []
    orig = pipeline.gemini
    try:
        pipeline.gemini = lambda prompt, json_mode=False: asked.append((prompt, json_mode)) or (
            "```json\n" + json.dumps(sk) + "\n```")
        assert skit.write_skit("Jake makes the fridge scream", CAST, "roommate pranks") == sk
        prompt, json_mode = asked[0]
        assert json_mode and all(name in prompt for name in CAST) and "subscribe" in prompt.lower()
        assert "Jake makes the fridge scream" in prompt and "roommate pranks" in prompt and "the landlord" in prompt
        assert all(w in prompt for w in ("shocked", "facepalm", "boing"))
        broken = json.loads(json.dumps(sk))
        broken["lines"][0]["face"] = "neutral"
        assert skit.rework_skit(broken, "Jake makes the fridge scream", CAST, "") == sk
        prompt = asked[1][0]
        assert skit.skit_checks(broken)[0][1] in prompt and "Nice fridge. Good fridge." in prompt  # the failure, the draft
        assert skit.DEFAULT_NICHE in prompt  # an empty niche falls back
    finally:
        pipeline.gemini = orig


def test_test_scene_loads():
    jake, voice = CAST["Jake"]
    assert voice == "channels/skits/voices/jake.wav" and jake.accessory == "cap"
    assert jake.color == (0xD9 / 255, 0x47 / 255, 0x3B / 255)
    assert list(CAST) == ["Jake", "Ben", "Mia", "Mr. Grumble"]
    sk = skit.parse_skit((ROOT / "channels" / "skits" / "test_scene.json").read_text(encoding="utf-8"), CAST)
    assert len(sk["lines"]) == 6 and list(sk["locations"]) == ["kitchen"] and sk["reveal_key"] == "ringtone"
    assert [l["reveal"] for l in sk["lines"]] == [False] * 4 + [True, False]
    assert sk["lines"][0]["sfx"] == "sting" and sk["lines"][4]["sfx"] == "boing"
    checks = skit.skit_checks(sk)  # saved before props: line 1 shows nothing, so the cold open and props fail
    assert sk["props"] == {} and not checks[0][0] and "shows nothing" in checks[0][1] and not checks[5][0]
    assert checks[6][0]  # and no one says their own name


def test_parse_keeps_known_tones():
    raw = json.dumps({"title": "T", "lines": [{"who": "Ben", "say": "a", "tone": "shout"},
                                              {"who": "Ben", "say": "b", "tone": "mumbling"},
                                              {"who": "Ben", "say": "c", "tone": 5}, {"who": "Ben", "say": "d"}]})
    assert [l["tone"] for l in skit.parse_skit(raw, CAST)["lines"]] == ["shout", "normal", "normal", "normal"]
    assert skit.TONES == ("normal", "excited", "shout", "whisper", "sarcastic", "nervous", "deadpan")


def test_prompt_asks_for_tone_and_no_capitals():
    prompt = skit._prompt("a prank", CAST, "")
    assert '"tone"' in prompt and all(t in prompt for t in skit.TONES)
    assert "capital" in prompt and "SCREAMING" not in prompt and "YOU" not in prompt  # the voice spells caps out


def test_prompt_asks_for_props_and_acted_lines():
    prompt = skit._prompt("a prank", CAST, "")
    assert '"props": {"name": "prompt"}' in prompt and '"show": ""' in prompt and "insert" in prompt
    assert "hook sight" in prompt and "own name" in prompt
    assert all(d in prompt for d in ("laugh when cracking up", "think when scheming", "cross_arms when unimpressed",
                                     "sneak when creeping", "pull when tugging", "push when pushing", "wave to greet"))
    assert "something to aim at" in prompt
    assert "no word of reveal_key" in prompt and "never the mystery thing" in prompt  # the hook sight keeps the secret
    assert "8 to 11 lines" in prompt and "15 to 25 seconds" in prompt and "14 to 16" not in prompt  # short: one gag
    assert "Line 1 moves" in prompt
    # Studio, Oct 29: question titles got 1.1-1.3K views each, "The Tiny Chair Prank Backfire" 7; the user, Oct 30:
    # titles start with two strong keywords, descriptions short and catchy
    assert "Roommate Prank: Why is the floor crunching?" in prompt and "starts with two strong keywords" in prompt
    assert 'the word "prank" only in those keywords' in prompt and "1 or 2 short, catchy sentences" in prompt


def test_suggest_skit_topics():
    asked = []
    reply = ["The screaming fridge: Jake hides a speaker in the fridge", "no colon here",
             "THE SOCK THIEF: Ben's socks vanish one by one", "Fake spider: Mia plants a rubber spider",
             "fake spider: the same name again", ": no name", "Desk swap: Jake moves Ben's desk an inch a day",
             "Too long: " + "x" * 100, 7, "Bubble wrap: the hallway floor crackles", "Extra: one more"]
    orig = pipeline.gemini
    try:
        pipeline.gemini = lambda prompt, json_mode=False: asked.append((prompt, json_mode)) or (
            "```json\n" + json.dumps(reply) + "\n```")
        got = skit.suggest_skit_topics(["The sock thief: socks vanish"], n=4, niche="office pranks")
        assert got == ["The screaming fridge: Jake hides a speaker in the fridge",
                       "Fake spider: Mia plants a rubber spider", "Desk swap: Jake moves Ben's desk an inch a day",
                       "Bubble wrap: the hallway floor crackles"]
        prompt, json_mode = asked[0]
        assert json_mode and "office pranks" in prompt and "- The sock thief: socks vanish" in prompt
        assert all(name in prompt for name in CAST)
        skit.suggest_skit_topics([])
        assert skit.DEFAULT_NICHE in asked[1][0] and "- (none)" in asked[1][0]
        assert "Comments viewers left" not in asked[1][0]
        skit.suggest_skit_topics([], asked=["Do one with a fake spider"])  # rivals' comments, niche-fit only
        assert "  - Do one with a fake spider" in asked[2][0] and "only ones that fit the niche" in asked[2][0]
        assert "this theme" not in asked[2][0] and "Best first" in asked[2][0]
        skit.suggest_skit_topics([], theme="bugs")  # Find best
        assert "- Every premise plays on this theme: bugs." in asked[3][0]
    finally:
        pipeline.gemini = orig


def test_test_scene_has_tones_and_cast_has_clips():
    sk = skit.parse_skit((ROOT / "channels" / "skits" / "test_scene.json").read_text(encoding="utf-8"), CAST)
    assert [l["tone"] for l in sk["lines"]][:2] == ["shout", "sarcastic"]
    assert not any(w.isupper() and len(w) > 1 for l in sk["lines"] for w in l["say"].split())
    for name, (_, voice) in CAST.items():
        clip = ROOT / voice
        assert clip.suffix == ".wav" and 6 <= pipeline.wav_seconds(clip) <= 10, (name, voice)


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
