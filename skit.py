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
- The Short shows exactly what it talks about: the prank the opening raises is the one we see happen, and every
  physical thing a line names that matters to the prank (the glued stapler, the plastic wrap in the doorway) is shown
  on screen as one of the props below, on the line that names it.

The story, in this order:
1. The cold open, line 1: drop viewers into the middle of the prank or its payoff at its strangest moment, never
   the set-up, a greeting or an introduction. Like: "Jake. Why is the fridge screaming?" It raises one burning
   question the rest of the Short answers, and teases the twist without giving it away: line 1 uses no word of
   the reveal. Its speaker is shocked, angry or scared, never neutral, and it has a sound effect. Line 1 moves:
   its "do" is jump, fall, shake or hands_up, never none, since a still first second gets swiped. Its speaker never
   says their own name, and no line does: a name in a line is always someone else's.
   Line 1 shows a prop: the hook sight, the strangest visible result of the prank, so viewers see what the line is
   shocked about but never its cause or the twist. For plastic wrap across a doorway, show "an empty-looking hallway
   doorway with a faint shine across it at face height", not the plastic wrap; for a glued stapler, "a stapler
   standing upright on a desk, its base stuck fast", not the glue. It keeps them curious until the reveal.
   First write 3 different candidate opening lines in "openings", then use the strongest as line 1: the one a
   viewer scrolling past can't swipe away from, with the most concrete, odd detail.
2. How it happened: the characters show how it got here by talking and acting, in the moment (no narrator, no
   "three hours earlier"): what the prankster set up and how the victim walked into it, in a line or two.
3. The escalation: each line raises the stakes or the absurdity. The victim's theories get wilder, the prankster
   doubles down. One gag, no side plots. A laugh every two or three lines: the funny is in specific, concrete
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
- 8 to 11 lines. Every line, line 1 included, is 2 to 7 spoken words: count them, never more than 7. That is 40
  to 60 words in all, about 15 to 25 seconds: most viewers are gone by 10 seconds, so every line earns its place.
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
- "do": the action that acts the line out: walk_in when someone arrives, walk_out when they leave, point to accuse,
  facepalm when it clicks, shrug to play innocent, hands_up to give up or panic, jump at a fright or a win, fall at
  the biggest shock, shake with panic or rage, laugh when cracking up at the victim, think when scheming or puzzling
  it out, cross_arms when unimpressed or waiting, sneak when creeping in to set up or slip away, pull when tugging
  at something stuck, push when pushing against something, wave to greet or taunt, none when the face says it all.
  point, pull and push need something to aim at: point at someone already in the room or at the prop the line
  shows; pull and push always show the thing pulled or pushed as that line's prop. walk_in only for someone who
  isn't already there. Exactly one of: {actions}.
- "sfx": one on line 1, one on the reveal and 1 to 3 on other big beats; most lines have "" for none. Exactly one
  of: {sfx}.
- "where": one of the location names.
- "show": a prop name when the line names that thing, points at it or reacts to it, so viewers see what is talked
  about; else "". Line 1 always shows the hook sight, and the reveal line always shows the prop that is the twist.
  A prop that would give the twist away is never shown before the reveal: an early line can show the mystery side
  instead, as its own prop (like "a doorway that looks empty").
- "reveal": true on the reveal line only, false on every other.

Also write:
- 1 or 2 locations, each a short name ("office") and a background prompt for an image model: the empty place, no
  people, in plain physical words (like "small open-plan office, two gray desks, a water cooler, big window with
  daylight"). Put in the furniture the prank needs (the desk, the couch): only the stickmen move.
- 1 to 3 props: the physical things the prank is made of or done to, which the lines name (like "glued stapler",
  "plastic wrap in the doorway", "speaker in the fridge"). Each is a short name and an image prompt for an insert
  shot: a close-up of that object in its place, in its prank state, in plain physical words, no people, no text
  (like "close-up of a red stapler stuck to a wooden desk by a thick blob of dried glue"). The twist itself must be
  one of the props, and line 1's hook sight is another, its own entry whenever the twist's prop would give it away.
  The hook sight's name and prompt use no word of reveal_key: name it for how it looks ("lumpy bed", "staring porch
  ornament"), never for what it really is.
- a title under 55 characters that starts with two strong keywords viewers search, like "Roommate Prank:" or
  "Office Prank:", then a curiosity hook the video pays off: a question or an odd sight from the victim's side, like
  "Roommate Prank: Why is the floor crunching?". Use the word "prank" only in those keywords, never as the hook
  itself ("The tiny chair prank backfire" gives the game away); no clickbait, all caps, emojis or hype words like
  insane or shocking.
- a description: 1 or 2 short, catchy sentences saying what the prank is, in the words people search ("roommate
  prank", "funny prank"), without giving away the reveal, then a short question viewers will want to answer in the
  comments. No hashtags.
- 3 to 5 tags without the # sign: "RoommateWars" first, then ones these viewers follow and search (like prank,
  roommates, funny, animation).
- "thumb": 2 to 4 big words for the thumbnail that make people tap, from the opening's mystery, never the reveal
  ("Who Moved My Desk").
- "reveal_key": the twist itself in 1 to 3 words, no filler words ("swapped ringtone"): what the prank turns out to
  be, never the mystery thing line 1 shows (for a roommate hiding under a pumpkin, "jake inside", not "pumpkin head").
The examples in this prompt show the shape only: never reuse their pranks or wording.
Return only JSON shaped like:
{{"openings": ["...", "...", "..."], "title": "...", "description": "...", "tags": ["..."], "thumb": "...",
  "locations": {{"office": "..."}}, "props": {{"name": "prompt"}}, "reveal_key": "...",
  "lines": [{{"who": "...", "say": "...", "face": "...", "tone": "...", "do": "...", "sfx": "", "where": "...",
             "show": "", "reveal": false}}]}}"""

SKIT_TOPICS_PROMPT = """Suggest {n} premises for funny animated prank skits, vertical YouTube Shorts on the channel
Roommate Wars, for teen and adult """ + pipeline.AUDIENCE + """: {niche}.
The cast, who play every skit:
{cast}
{theme}- Each is one harmless, relatable prank that roommates, coworkers, classmates or siblings really pull, somewhere
  viewers know (an apartment, an office, a classroom), with room for a twist or a prank back at the end.
- Never dangerous or cruel: no injuries, fire, electricity, weapons, fake emergencies, fake police or fake deaths,
  nothing done to food or medicine someone takes, no broken or stolen belongings, no jokes about anyone's body, money
  or a group of people. Advertiser-friendly: no swearing, sexual content, drugs or alcohol.
- Each is different from the others and from these, which are already used, in any wording:
{avoid}
{asked}Each line is a short name for the prank, a colon, then a one-line premise saying who pranks whom, under 90
characters in all, like "The screaming fridge: Jake hides a speaker in the fridge and Ben blames the fridge".
Best first: the premise viewers are most likely to watch to the end, rewatch and share leads.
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


def _tidy(say: str) -> str:
    """say as spoken, but a lone lowercase "i" (i'm, i'll...) is "I" and the first letter is a capital."""
    return re.sub(r"^\W*[a-z]", lambda m: m.group().upper(), re.sub(r"\bi\b", "I", say.strip()))


def _named(say: str, props, secret: set, names: set) -> str:
    """The first prop, secrets aside, a word of whose name the line says: a whole word of 4+ letters, plural or not, no
    filler or cast name (so "soda can" is never "can't" and "desk fan" never "fantastic")."""
    for prop in props:
        words = [w for w in re.findall(r"[a-z]{4,}", prop.lower()) if w not in FILLER and w not in names]
        if prop not in secret and any(re.search(rf"\b{w}(?:e?s)?\b", say, re.IGNORECASE) for w in words):
            return prop
    return ""


def parse_line(line, n: int, cast: dict, places: dict, props: dict) -> dict:
    """Line n of a Gemini script, checked and filled in: an unknown face, tone, action, sound effect, place or prop
    falls back; a speaker who isn't in the cast or a line with no words is a ValueError (episode.py's lines too)."""
    line = line if isinstance(line, dict) else {}
    who, say = line.get("who"), line.get("say")
    if not isinstance(who, str) or who not in cast:
        raise ValueError(f"line {n}: {who!r} is not in the cast ({', '.join(cast)})")
    if not isinstance(say, str) or not say.strip():
        raise ValueError(f"line {n} has no words")
    return {"who": who, "say": _tidy(say), "face": _pick(line.get("face"), FACES, "neutral"),
            "tone": _pick(line.get("tone"), TONES, "normal"), "do": _pick(line.get("do"), ACTIONS, "none"),
            "sfx": _pick(line.get("sfx"), SFX, ""), "where": _pick(line.get("where"), places, next(iter(places), "")),
            "show": _pick(line.get("show"), props, ""), "reveal": line.get("reveal") is True}


def parse_skit(raw: str, cast: dict) -> dict:
    """Gemini's skit JSON, checked and filled in. An unknown face, tone, action, sound effect, place or prop falls
    back, since a stickman can always be drawn and voiced; a missing title, no lines, a line with no words or a speaker
    who isn't in the cast is a ValueError, since there is no one to voice it."""
    data = json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw))
    if not isinstance(data, dict) or not isinstance(data.get("title"), str) or not data["title"].strip():
        raise ValueError("missing title")
    if not isinstance(data.get("lines"), list) or not data["lines"]:
        raise ValueError("no lines")
    places = data.get("locations")
    places = {str(k): str(v) for k, v in places.items()} if isinstance(places, dict) else {}
    props = data.get("props")
    props = {str(k): str(v) for k, v in list(props.items())[:3]} if isinstance(props, dict) else {}
    lines = [parse_line(line, n, cast, places, props) for n, line in enumerate(data["lines"], 1)]
    at = next((i for i, l in enumerate(lines) if l["reveal"]), len(lines))
    key = [w for w in re.findall(r"[a-z]{3,}", str(data.get("reveal_key", "")).lower()) if w not in FILLER]
    twist = [p for p in props if any(re.search(rf"\b{k}", p, re.IGNORECASE) for k in key)]
    secret = set(twist) | ({lines[at]["show"]} if at < len(lines) else set())
    names = {w for name in cast for w in re.findall(r"[a-z]{3,}", name.lower())}
    for i, l in enumerate(lines):  # a thing a line names is shown even when Gemini left "show" empty; the reveal only
        # ever shows the twist, else nothing, so the props check still flags it
        l["show"] = l["show"] or _named(l["say"], twist if i == at else props, secret if i < at else set(), names)
    for k in ("description", "thumb", "reveal_key"):
        data[k] = data[k].strip() if isinstance(data.get(k), str) else ""
    tags = data.get("tags")
    data["tags"] = [t for t in tags if isinstance(t, str)] if isinstance(tags, list) else []
    data.update(title=data["title"].strip(), locations=places, props=props, lines=lines)
    return data


def estimate_seconds(text: str) -> float:
    return max(0.8, len(text.split()) / WORDS_PER_SECOND)


def present(skit: dict) -> list[set[str]]:
    """Who is in the room on each line: everyone from the start but those whose first line is a walk_in, who arrive on
    it; a walk_out leaves after its line; anyone who speaks is back (Gemini forgets entrances)."""
    first = {}
    for ln in skit["lines"]:
        first.setdefault(ln["who"], ln["do"])
    here, out = {w for w, do in first.items() if do != "walk_in"}, []
    for ln in skit["lines"]:
        here.add(ln["who"])
        out.append(set(here))
        if ln["do"] == "walk_out":
            here.discard(ln["who"])
    return out


def skit_checks(skit: dict, seconds: list[float] | None = None) -> list[tuple[bool, str]]:
    """The Short's rules, (passed, message) each: cold open, reveal, subscribe, pattern interrupt, length, props
    shown, own name, aimed actions. seconds is each line's length (estimated from its words when None); lines are
    GAP apart. Skits saved before props have no "props" or "show" keys."""
    lines = skit["lines"]
    seconds = [estimate_seconds(l["say"]) for l in lines] if seconds is None else seconds
    starts = [sum(seconds[:i]) + GAP * i for i in range(len(lines))]
    total = starts[-1] + seconds[-1]

    first = lines[0]
    words = len(first["say"].split())
    key = [w for w in re.findall(r"[a-z]{3,}", skit.get("reveal_key", "").lower()) if w not in FILLER]
    sight = first.get("show", "")
    given = [w for w in key if re.search(rf"\b{w}", f"{sight} {skit.get('props', {}).get(sight, '')}", re.IGNORECASE)]
    cold = ((False, f"Cold open: line 1 has {words} words and a {first['face']} face; keep it to 10 words, shocked, "
                    "angry or scared") if words > 10 or first["face"] == "neutral" else
            (False, "Cold open: line 1 stands still or is silent; give it an action (jump, fall, shake, hands_up) and a "
                    "sound effect") if first["do"] == "none" or not first["sfx"] else
            (False, "Cold open: line 1 shows nothing; show the strange sight it is shocked about (a prop), without the "
                    "twist") if not sight else
            (False, f"Cold open: line 1's picture gives the twist away (“{given[0]}” in the hook sight's name or prompt); "
                    "rename or redraw it for how it looks, or make reveal_key the twist, not the thing shown")
            if given else (True, f"Cold open: {words} words, {first['face']} face, shows “{sight}”"))

    at = next((i for i, l in enumerate(lines) if l["reveal"]), None)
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

    # Facebook's retention on an early skit: half gone by 5 s, 18% left at 11 s; one-gag Shorts this short do best
    length = (15 <= total <= 25, f"Length: {total:.0f} s" if 15 <= total <= 25 else
              f"Length: {total:.0f} s; aim for 15 to 25 s")

    shown = sum(bool(l.get("show")) for l in lines)
    props = ((False, "Props: no line shows the prank; add the things the lines name as props, the twist one of them, "
                     "and show each on the lines that name it, the twist on the reveal line") if not shown else
             (False, "Props: the reveal shows nothing; add the twist as a prop and show it on the reveal line, and "
                     "show each thing a line names") if at is not None and not lines[at].get("show") else
             (True, f"Shows the prank: {shown} of {len(lines)} lines show its props"
                    + (", the reveal included" if at is not None else "")))

    # A name's words ending in "." are titles (Mr.), so Mr. Grumble saying "Grumble" counts but "Mr" alone doesn't.
    own = next((i for i, l in enumerate(lines) for w in l["who"].split()
                if not w.endswith(".") and re.search(rf"\b{re.escape(w)}\b", l["say"], re.IGNORECASE)), None)
    name = ((True, "No one says their own name") if own is None else
            (False, f"Line {own + 1}: {lines[own]['who']} says their own name; give the line to someone else or drop "
                    "the name"))

    here = present(skit)

    def aimless(i: int, l: dict) -> str:
        if l["do"] in ("pull", "push") and not l.get("show"):
            return (f"Line {i + 1}: {l['who']} does {l['do']} at nothing we can see; show the thing as a prop on that "
                    "line, or pick another action")
        if l["do"] == "point" and not l.get("show") and not here[i] - {l["who"]}:
            return f"Line {i + 1}: {l['who']} points at no one; show the prop or bring someone in first"
        if l["do"] == "walk_in" and i and l["who"] in here[i - 1]:
            return f"Line {i + 1}: {l['who']} walks in but is already here; walk_in only when someone arrives"
        return ""
    miss = next((m for i, l in enumerate(lines) if (m := aimless(i, l))), "")
    aim = (not miss, miss or "Every action has something to act on")
    return [cold, reveal, subscribe, interrupt, length, props, name, aim]


def write_skit(topic: str, cast: dict, niche: str) -> dict:
    return parse_skit(pipeline.gemini(_prompt(topic, cast, niche), json_mode=True), cast)


def rework_skit(skit: dict, topic: str, cast: dict, niche: str) -> dict:
    """A rewrite of skit that fixes the checks it fails (judged on estimated line lengths)."""
    failed = "\n".join(f"- {msg}" for ok, msg in skit_checks(skit) if not ok)
    draft = json.dumps(skit, ensure_ascii=False)
    return parse_skit(pipeline.gemini(_prompt(topic, cast, niche) + REWORK.format(failed=failed, draft=draft),
                                      json_mode=True), cast)


def suggest_skit_topics(avoid: list[str], n: int = 5, niche: str = "", asked=(), theme: str = "") -> list[str]:
    """Up to n fresh prank premises from Gemini for the cast, best first, each "Short name: one-line premise", none
    repeating a name in avoid (or each other), case aside. niche is the channel's (empty: DEFAULT_NICHE); theme
    narrows it (Find best); asked, viewers' comments on rival Shorts (pipeline.asked_block)."""
    cast = load_cast(pipeline.ROOT / "channels" / "skits" / "cast.json")
    who = "\n".join(f"- {name}: {m.role}" for name, m in cast.items())
    theme = f"- Every premise plays on this theme: {theme}.\n" if theme.strip() else ""
    raw = pipeline.gemini(SKIT_TOPICS_PROMPT.format(n=n * 2, niche=niche.strip().rstrip(".") or DEFAULT_NICHE,
                                                    cast=who, theme=theme,
                                                    avoid="\n".join(f"- {a}" for a in avoid) or "- (none)",
                                                    asked=pipeline.asked_block(asked)),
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
