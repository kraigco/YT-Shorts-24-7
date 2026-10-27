"""Roommate Wars skit scripts: Gemini writes a stickman prank skit as JSON, parse_skit makes it safe to voice and draw,
and skit_checks flags a script that breaks the Short's rules (docs/superpowers/specs/2026-10-27-stickman-skits-channel-
design.md, "One Short")."""
import json
import re
from pathlib import Path

import pipeline
from sfx import NAMES as SFX
from stickman import ACTIONS, FACES, Character

TONES = ("normal", "excited", "shout", "whisper", "sarcastic", "nervous", "deadpan")  # how a line is said (voices.py)
WORDS_PER_SECOND = 2.6
GAP = 0.15  # seconds between lines, as the renderer spaces them
SUBSCRIBE = re.compile(r"\bsubscribe\b", re.IGNORECASE)
DEFAULT_NICHE = "harmless, relatable pranks between roommates, coworkers, classmates and siblings"
# Words of 3+ letters that say nothing about the twist, so "the ringtone" doesn't flag every opening with "the".
FILLER = {"the", "and", "his", "her", "its", "was", "you", "your", "with", "from", "that", "this", "their", "who"}


def load(job: Path) -> dict:
    """The job's skit, as runner saved it after parse_skit."""
    return json.loads((job / "skit.json").read_text(encoding="utf-8"))


def caption(job: Path) -> str:
    """The post's description, in one block to paste: title, description and hashtags. Unlike Lantern's, no
    "Format:" line, since skits aren't in Lantern's story-format test. Saved as caption.txt for the dashboard."""
    data = load(job)
    text = "\n\n".join(part for part in (data["title"].strip(), data.get("description", "").strip(),
                                         pipeline.hashtags(data.get("tags", []))) if part)
    (job / "caption.txt").write_text(text, encoding="utf-8")
    return text


class Member(tuple):
    """A cast member as load_cast gives it, (character, voice id); .role is its cast.json role, for the prompt."""
    role = ""


def load_cast(path: Path) -> dict[str, tuple[Character, str]]:
    """cast.json's members by name: (character, voice id). Colors are "#RRGGBB" there, 0-1 RGB here."""
    cast = {}
    for m in json.loads(Path(path).read_text(encoding="utf-8")):
        hexa = m["color"].lstrip("#")
        member = Member((Character(m["name"], m["accessory"], tuple(int(hexa[i:i + 2], 16) / 255 for i in (0, 2, 4))),
                         m["voice"]))
        member.role = m.get("role", "")
        cast[m["name"]] = member
    return cast


SKIT_PROMPT = """Write a funny animated prank skit for a vertical YouTube Short on the channel Roommate Wars, about: {topic}
The channel: {niche}. It is for teen and adult """ + pipeline.AUDIENCE + """, uploaded as not made for kids: the
characters are cartoon stickmen, but the humor is sharp and grown-up, never a kids' show (no baby talk, no lessons).

The cast, the only ones who speak (no narrator, no extras):
{cast}
Use 2 or 3 of them, whoever suits this prank, in character: their roles drive the jokes.

The prank:
- Harmless and relatable: a prank roommates, coworkers, classmates or siblings really pull, somewhere viewers know
  (an apartment, an office, a classroom). It is funny because of the reactions and the twist, never because someone
  is hurt, truly scared or humiliated.
- Never dangerous or cruel: no injuries, fire, electricity, weapons, fake emergencies, fake police, fake break-ins or
  fake deaths, nothing done to food or medicine someone takes, no broken or stolen belongings, nothing that makes
  anyone believe they are in real danger, no jokes about anyone's body, money or a group of people.
- Advertiser-friendly: no swearing (not even bleeped), sexual content, drugs, alcohol or violence. A stickman
  falling over in surprise is fine; getting hurt is not.
- The Short shows exactly what it talks about: the prank the opening raises is the one we see happen.

The story, in this order:
1. The cold open, line 1: drop viewers into the middle of the prank or its payoff at its strangest moment, never
   the set-up, a greeting or an introduction. Like: "Jake. Why is the fridge screaming?" It raises one burning
   question the rest of the Short answers, and teases the twist without giving it away: line 1 uses no word of
   the reveal. Its speaker is shocked, angry or scared, never neutral, and it has a sound effect.
   First write 3 different candidate opening lines in "openings", then use the strongest as line 1: the one a
   viewer scrolling past can't swipe away from, with the most concrete, odd detail.
2. How it happened: the characters show how it got here by talking and acting, in the moment (no narrator, no
   "three hours earlier"): what the prankster set up and how the victim walked into it.
3. The escalation: each line raises the stakes or the absurdity. The victim's theories get wilder, the prankster
   doubles down, someone else gets pulled in. A laugh every two or three lines: the funny is in specific, concrete
   details (never just "something weird"), in the victim overreacting while the prankster plays innocent badly,
   and in a small detail planted early that the reveal pays off.
4. The big reveal, the reward for staying: the twist the opening promised, such as who really pranked whom, the
   prank's full result shown at last, or a prank back that turns the tables. It is the funniest line of the Short,
   with a strong face and a sound effect, and it is the second- or third-to-last line, never earlier. Mark it
   "reveal": true; it is the only line marked.
5. The subscribe line, right after the reveal: one in-character line with the word "subscribe" that keeps the joke
   going, worded fresh for this prank (like "Subscribe, or Mia pranks you next!").
6. The video then cuts straight from the last line back to line 1 and replays: write the last line so the opening
   could follow it.

Pace (it is checked strictly):
- 14 to 16 lines. Every line, line 1 included, is 2 to 7 spoken words: count them, never more than 7. That is 80
  to 105 words in all, about 30 to 45 seconds.
- Something changes on every line: a different speaker, a different face, or an action. Never give one speaker the
  same face twice in a row with "do": "none".
- Spoken American English, how people really talk: contractions, interruptions, short punchy lines. Never write a
  word in all capitals, not even for emphasis: the voice reads capitals letter by letter. Emphasis comes from the
  face and the tone. "say" is exactly what is spoken and shown as the caption: no stage directions, emojis, sound
  words ("*gasp*", "hahaha") or speaker names in front.

Each line gives:
- "who": exactly one cast name above, spelled the same.
- "say": the spoken words.
- "face", exactly one of: {faces}.
- "tone": how the line is said, fitting the moment and the face: excited for happy energy, shout for yelling in
  shock or rage, whisper for plotting or a secret, sarcastic for dry mockery, nervous when caught out or scared,
  deadpan for flat and unimpressed, normal for plain talk. Vary it: the voice acts it. Exactly one of: {tones}.
- "do": walk_in when someone arrives, walk_out when they leave, point to accuse, facepalm when it clicks, shrug to
  play innocent, hands_up to give up or panic, jump at a fright or a win, fall at the biggest shock, shake with
  panic or rage, none when the face says it all. Exactly one of: {actions}.
- "sfx": one on line 1, one on the reveal and 1 to 3 on other big beats; most lines have "" for none. Exactly one
  of: {sfx}.
- "where": one of the location names.
- "reveal": true on the reveal line only, false on every other.

Also write:
- 1 or 2 locations, each a short name ("office") and a background prompt for an image model: the empty place, no
  people, in plain physical words (like "small open-plan office, two gray desks, a water cooler, big window with
  daylight"). Put in the props the prank needs (the desk, the couch): only the stickmen move.
- a title under 40 characters, so the Shorts feed shows all of it: a curiosity hook the video pays off, like "He
  thought his chair was haunted"; no clickbait, all caps, emojis or hype words like insane or shocking.
- a description: 2 or 3 plain sentences saying what the prank is, in the words people search ("roommate prank",
  "funny prank"), without giving away the reveal, then a short question viewers will want to answer in the
  comments. No hashtags.
- 3 to 5 tags without the # sign: "RoommateWars" first, then ones these viewers follow and search (like prank,
  roommates, funny, animation).
- "thumb": 2 to 4 big words for the thumbnail that make people tap, from the opening's mystery, never the reveal
  ("Who Moved My Desk").
- "reveal_key": the twist itself in 1 to 3 words, no filler words ("swapped ringtone").
The examples in this prompt show the shape only: never reuse their pranks or wording.
Return only JSON shaped like:
{{"openings": ["...", "...", "..."], "title": "...", "description": "...", "tags": ["..."], "thumb": "...",
  "locations": {{"office": "..."}}, "reveal_key": "...",
  "lines": [{{"who": "...", "say": "...", "face": "...", "tone": "...", "do": "...", "sfx": "", "where": "...",
             "reveal": false}}]}}"""

SKIT_TOPICS_PROMPT = """Suggest {n} premises for funny animated prank skits, vertical YouTube Shorts on the channel
Roommate Wars, for teen and adult """ + pipeline.AUDIENCE + """: {niche}.
The cast, who play every skit:
{cast}
- Each is one harmless, relatable prank that roommates, coworkers, classmates or siblings really pull, somewhere
  viewers know (an apartment, an office, a classroom), with room for a twist or a prank back at the end.
- Never dangerous or cruel: no injuries, fire, electricity, weapons, fake emergencies, fake police or fake deaths,
  nothing done to food or medicine someone takes, no broken or stolen belongings, no jokes about anyone's body, money
  or a group of people. Advertiser-friendly: no swearing, sexual content, drugs or alcohol.
- Each is different from the others and from these, which are already used, in any wording:
{avoid}
Each line is a short name for the prank, a colon, then a one-line premise saying who pranks whom, under 90
characters in all, like "The screaming fridge: Jake hides a speaker in the fridge and Ben blames the fridge".
Return only JSON shaped like:
["Short name: one-line premise"]"""

REWORK = """

A draft of this skit broke these rules:
{failed}
Rewrite it so every rule above holds, keeping its prank, its cast and its best jokes. Return the whole skit.
Draft:
{draft}"""


def _prompt(topic: str, cast: dict, niche: str) -> str:
    who = "\n".join(f"- {name}: {m.role}" if getattr(m, "role", "") else f"- {name}" for name, m in cast.items())
    return SKIT_PROMPT.format(topic=topic, niche=niche.strip().rstrip(".") or DEFAULT_NICHE, cast=who,
                              faces=", ".join(FACES), tones=", ".join(TONES), actions=", ".join(ACTIONS),
                              sfx=", ".join(SFX))


def _pick(value, allowed, default):
    return value if isinstance(value, str) and value in allowed else default


def parse_skit(raw: str, cast: dict) -> dict:
    """Gemini's skit JSON, checked and filled in. An unknown face, tone, action, sound effect or place falls back,
    since a stickman can always be drawn and voiced; a missing title, no lines, a line with no words or a speaker who
    isn't in the cast is a ValueError, since there is no one to voice it."""
    data = json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw))
    if not isinstance(data, dict) or not isinstance(data.get("title"), str) or not data["title"].strip():
        raise ValueError("missing title")
    if not isinstance(data.get("lines"), list) or not data["lines"]:
        raise ValueError("no lines")
    places = data.get("locations")
    places = {str(k): str(v) for k, v in places.items()} if isinstance(places, dict) else {}
    first = next(iter(places), "")
    lines = []
    for n, line in enumerate(data["lines"], 1):
        line = line if isinstance(line, dict) else {}
        who, say = line.get("who"), line.get("say")
        if not isinstance(who, str) or who not in cast:
            raise ValueError(f"line {n}: {who!r} is not in the cast ({', '.join(cast)})")
        if not isinstance(say, str) or not say.strip():
            raise ValueError(f"line {n} has no words")
        lines.append({"who": who, "say": say.strip(), "face": _pick(line.get("face"), FACES, "neutral"),
                      "tone": _pick(line.get("tone"), TONES, "normal"), "do": _pick(line.get("do"), ACTIONS, "none"),
                      "sfx": _pick(line.get("sfx"), SFX, ""), "where": _pick(line.get("where"), places, first), "reveal": line.get("reveal") is True})
    for k in ("description", "thumb", "reveal_key"):
        data[k] = data[k].strip() if isinstance(data.get(k), str) else ""
    tags = data.get("tags")
    data["tags"] = [t for t in tags if isinstance(t, str)] if isinstance(tags, list) else []
    data.update(title=data["title"].strip(), locations=places, lines=lines)
    return data


def estimate_seconds(text: str) -> float:
    return max(0.8, len(text.split()) / WORDS_PER_SECOND)


def skit_checks(skit: dict, seconds: list[float] | None = None) -> list[tuple[bool, str]]:
    """The Short's rules, (passed, message) each: cold open, reveal, subscribe, pattern interrupt, length. seconds is
    each line's length (estimated from its words when None); lines are GAP apart."""
    lines = skit["lines"]
    seconds = [estimate_seconds(l["say"]) for l in lines] if seconds is None else seconds
    starts = [sum(seconds[:i]) + GAP * i for i in range(len(lines))]
    total = starts[-1] + seconds[-1]

    first = lines[0]
    words = len(first["say"].split())
    cold = (words <= 10 and first["face"] != "neutral",
            f"Cold open: {words} words, {first['face']} face" if words <= 10 and first["face"] != "neutral" else
            f"Cold open: line 1 has {words} words and a {first['face']} face; keep it to 10 words, shocked, angry or "
            "scared")

    at = next((i for i, l in enumerate(lines) if l["reveal"]), None)
    key = [w for w in re.findall(r"[a-z]{3,}", skit.get("reveal_key", "").lower()) if w not in FILLER]
    spoiled = [w for w in key if re.search(rf"\b{w}", first["say"], re.IGNORECASE)]
    share = round(100 * starts[at] / total) if at is not None else 0
    reveal = ((False, "Reveal: no line is marked; end on a twist that rewards staying") if at is None else
              (False, f"Reveal: starts at {share}% of the Short; move it into the last quarter")
              if starts[at] < 0.75 * total else
              (False, f"Reveal: line 1 already says “{spoiled[0]}”; tease the twist, don't give it away") if spoiled
              else (True, f"Reveal at {share}%, in the last quarter, not given away"))

    subscribed = any(SUBSCRIBE.search(l["say"]) for l in lines[(-1 if at is None else at) + 1:])
    subscribe = (subscribed, "Subscribe line after the reveal" if subscribed else
                 "No subscribe line after the reveal: add one in character, like “Subscribe, or Mia pranks you next!”")

    changes = [i for i, l in enumerate(lines) if i == 0 or l["do"] != "none" or
               (l["who"], l["face"]) != (lines[i - 1]["who"], lines[i - 1]["face"])]
    stretch, n = max(((starts[j] if j < len(lines) else total) - starts[i], i + 1)
                     for i, j in zip(changes, changes[1:] + [len(lines)]))
    interrupt = (stretch <= 3.0, f"Something changes at least every {stretch:.1f} s" if stretch <= 3.0 else
                 f"Pattern interrupt: {stretch:.1f} s from line {n} with no new speaker, face or action; keep each "
                 "stretch to 3 s with shorter lines, a face change or an action")

    length = (30 <= total <= 60, f"Length: {total:.0f} s" if 30 <= total <= 60 else
              f"Length: {total:.0f} s; aim for 30 to 60 s")
    return [cold, reveal, subscribe, interrupt, length]


def write_skit(topic: str, cast: dict, niche: str) -> dict:
    return parse_skit(pipeline.gemini(_prompt(topic, cast, niche), json_mode=True), cast)


def rework_skit(skit: dict, topic: str, cast: dict, niche: str) -> dict:
    """A rewrite of skit that fixes the checks it fails (judged on estimated line lengths)."""
    failed = "\n".join(f"- {msg}" for ok, msg in skit_checks(skit) if not ok)
    draft = json.dumps(skit, ensure_ascii=False)
    return parse_skit(pipeline.gemini(_prompt(topic, cast, niche) + REWORK.format(failed=failed, draft=draft),
                                      json_mode=True), cast)


def suggest_skit_topics(avoid: list[str], n: int = 5, niche: str = "") -> list[str]:
    """Up to n fresh prank premises from Gemini for the cast, each "Short name: one-line premise", none repeating a
    name in avoid (or each other), case aside. niche is the channel's (empty: DEFAULT_NICHE)."""
    cast = load_cast(pipeline.ROOT / "channels" / "skits" / "cast.json")
    who = "\n".join(f"- {name}: {m.role}" for name, m in cast.items())
    raw = pipeline.gemini(SKIT_TOPICS_PROMPT.format(n=n * 2, niche=niche.strip().rstrip(".") or DEFAULT_NICHE,
                                                    cast=who, avoid="\n".join(f"- {a}" for a in avoid) or "- (none)"),
                          json_mode=True)
    items = json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw))
    used, picks = {a.split(":", 1)[0].strip().casefold() for a in avoid}, []
    for item in items if isinstance(items, list) else []:
        line = item.strip() if isinstance(item, str) else ""
        name, colon, premise = line.partition(":")
        name = name.strip().casefold()
        if colon and name and premise.strip() and len(line) <= 100 and "\n" not in line and name not in used:
            used.add(name)
            picks.append(line)
    return picks[:n]
