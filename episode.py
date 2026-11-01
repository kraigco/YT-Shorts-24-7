"""Long-form episodes (docs/superpowers/specs/2026-10-31-long-form-episodes-design.md, "Episode script"): Gemini writes
one 8-10 minute episode of a season as a cold open, 4-6 chapters and a closing, in skit-format lines; parse_episode
makes it safe to voice and draw, and episode_checks flags an episode that breaks its rules. Lantern Tales' episodes are
narrated to "you", the stickman on screen, and keep to the legend's Wikipedia article; Roommate Wars' are a Prank War
between the cast."""
import functools
import json
import math
import random
import re
from pathlib import Path

import channels
import pipeline as p
import series
import skit
from sfx import NAMES as SFX
from stickman import ACTIONS, FACES

MIN_S, MAX_S, HOOK_S = 480, 600, 10  # seconds: an episode's spoken length, and when its first line is heard by
POCKET_WPS = 3.1  # words a second Pocket speaks, measured on Task 12's two episodes (3.09-3.14); Chatterbox: skit's 2.6
PROP_SHARE = 0.25  # Lantern: the least share of lines that show a prop, so one hero close-up never holds for minutes
WRITE_S = 300  # s Gemini may take to write an episode: ~27k tokens with Flash's thinking, minutes, not a Short's 60
SCRIPT = "episode_script.json"  # an episode job's script as parse_episode gave it; its cold open is never reused
HOOK_FACES = ("shocked", "scared", "angry")
# Each channel's cold-open shapes, mid-action (never the Shorts' fact-led pipeline.HOOKS). An episode's shape turns
# with n, so no two episodes of a season open the same way: the same opening every time reads as mass-produced, which
# YouTube demonetizes.
LANTERN_HOOKS = ("you, mid-run, with something you can't see yet right behind you",
                 "your hand on a door, a latch or a light switch as something answers from the other side",
                 "the one sound in the dark, and what you do in that second",
                 "the lantern's flame showing you something that should not be there",
                 "you counting something that keeps changing (the third set of tracks, the fourth knock)",
                 "a warning you were given, coming true as you watch",
                 "you hiding, holding your breath, as it passes close enough to touch",
                 "the second before you turn around, cut before you see what is there")
SKIT_HOOKS = ("the prank's strangest result, mid-reaction, before anyone knows who did it",
              "the victim's furious question about one odd, concrete detail",
              "the prankster caught in the middle of setting a prank up",
              "a precise number with its consequence (the ninth sticky note, two hours of silence)",
              "a sound nobody can place, and the first wild guess about it",
              "a truce offered at the worst possible moment",
              "someone walking into a room that is wrong in one exact way",
              "the second before a prank goes off, cut before anyone sees how it ends")

EPISODE_PROMPT = """Write episode {n} of {planned} of "{title}", a series of {minutes} minute animated episodes in 16:9
on the YouTube channel {channel}, for {audience}.
The season: {premise}
{story}
{cast}
The story so far:
{so_far}
This episode, Ep. {n}: {arc}
{next}
Every episode is a new story beat, never an earlier one's template with new names or places: YouTube takes the ads
off mass-produced, repetitive videos. Pick up from the last episode by name (a person, place or thing from its
summary), then move the season on.

The episode, in this order:
1. The cold open, all heard in the first {hook_s} seconds: drop viewers into this episode's {moment} moment,
   mid-action, never a greeting, a recap or an introduction. Line 1 is shaped as {hook}, in 15
   words or fewer. Its face is shocked, scared or angry, never neutral; it moves ("do" is jump, fall, shake or
   hands_up, never none) and has a sound effect. Hold the outcome back: the episode comes back to that moment later
   and only then shows how it ends. First write 3 different candidate first lines in "openings", then use the
   strongest as line 1: the one a viewer scrolling past can't leave, with the most concrete, odd detail.
   Never reuse or echo the cold opens of earlier episodes, their moment or their words:
{cold_opens}
2. 4 to 6 chapters of about 90 seconds each (about 200 to 250 spoken words), the episode's story in order. Each
   chapter happens on one day, its "day" like "DAY {day}": this episode starts on Day {day} or later, and each
   chapter's day is later than the one before (DAY 9, DAY 10, DAY 12), never the same day twice. {opens}{mood}
   Each chapter ends on a small cliffhanger: its last line asks a question or holds something back, never the
   answer, and the next chapter picks it up.
3. {final}
4. The closing: one line that asks viewers to subscribe{ask}, worded fresh for this episode, with the word
   "subscribe", never "follow".

Length: about {words} spoken words in all, {minutes} minutes said aloud: count them.

{lines}
- Spoken American English, how people really talk: contractions, short punchy sentences. Never write a word in all
  capitals: the voice reads capitals letter by letter. "say" is exactly what is spoken and shown as the subtitle: no
  stage directions, emojis, sound words ("*gasp*") or speaker names in front.
- Sound like a person telling it, never like AI: no "not X but Y" contrasts, no line that only restates the one
  before, no run-ups like "Here's the thing", and never the words delve, testament, tapestry, pivotal, crucial,
  intricate, vibrant or nestled.
- Advertiser-friendly, so it earns full ads: {safe} Never the words blood, gore, corpse, murder, killer, stabbed or
  suicide, or anything as graphic: they take the ads off.
- Never a real death, disaster or tragedy, even when the article tells one: the story steps around it. Never the
  words died, deaths, dead, victims, killed, collapse, disaster, tragedy, drowned or crash.

Also write:
- "locations": every place this episode happens in, each a short name and a background prompt for an image model:
  the empty place, no people, in plain physical words, wide. Use the season's places by their exact names and
  prompts, and add at most 3 new ones:
{places}
- "props": 6 to 10 things the lines show as insert shots ({props}), each a short name and an image prompt: a
  close-up of that object in its place, in plain physical words, no people, no text.{creature}
- "title": under 45 characters, this episode's own curiosity hook from its cold open, without the season's name or
  the episode number (they are added), in normal capitals, never a word in all caps (an acronym like TNT aside); no
  clickbait, emojis or hype words like insane or shocking.
- "description": 1 or 2 short sentences saying what happens in this episode, in the words people search, without
  giving its ending away, then a short question viewers will want to answer in the comments. No hashtags.
- "tags": 5 to 8 tags without the # sign: "{tag}" first, then ones these viewers search.
- "thumb": 2 to 4 big words for the thumbnail from the cold open's mystery, never its answer.
- "summary": 2 or 3 sentences of what happens in this episode and how it ends, naming the people, places and things
  by name, for writing the next episode.
The examples in this prompt show the shape only: never reuse their wording.
Return only JSON shaped like:
{{"openings": ["...", "...", "..."], "title": "...", "description": "...", "tags": ["..."], "thumb": "...",
  "summary": "...", "locations": {{"name": "prompt"}}, "props": {{"name": "prompt"}}, "cold_open": [LINE],
  "chapters": [{{"day": "DAY {day}", "title": "...",{mood_key} "lines": [LINE]}}], "closing": [LINE]}}
where each LINE is {line}"""

LANTERN_LINES = """The narration: one narrator tells it all to "you", the viewer, in the second person and the present
tense, like "Day 9. The calls stopped at midnight. You lift the lantern."
- You are the stickman on screen, in a beanie, carrying a lantern, acting out each line as it is said; no one else
  is ever on screen. Other people in the legend are only talked about, heard, or seen as a shadow.
- Every real fact (each name, date, place, number and report) comes only from the article below, exactly as it
  gives it. What you go through is this episode's own survival story, framed as "you" living the legend ("you hear
  it before you see it"), never stated as history: never say anything happened that the article doesn't say.
- The creature, whenever it is seen or described: {creature}
- No gore and no deaths on screen, and you are never badly hurt.
Each line is one sentence of 3 to 15 spoken words and gives:
- "say": the spoken words.
- "face": your face as it is said, exactly one of: {faces}.
- "do": what you do as it is said: walk_in when you arrive, walk_out when you leave, point at what you see,
  hands_up in panic, jump at a fright, fall at the biggest shock, shake with fear, think when puzzling it out, sneak
  when creeping, pull or push at something stuck (showing it as the line's prop), none when the face says it all.
  Exactly one of: {actions}.
- "sfx": one on line 1 and on the big frights; most lines have "" for none. Exactly one of: {sfx}.
- "where": one of the location names.
- "show": a prop name when the line names that thing or reacts to it, so viewers see what is talked about; else "".
  At least one line in four shows a prop, reusing the props above (each is drawn once), so the picture keeps
  changing.
- "reveal": true on one line in each chapter, the one that answers its question, a line or two before the chapter
  ends; false on every other."""

SKIT_LINES = """The dialogue, spoken by the cast above only (no narrator, no extras), in character: their roles drive
the jokes. Teen and adult humor, sharp and grown-up, never a kids' show (no baby talk, no lessons).
- Each chapter is one prank or one payback in the war, harmless and relatable, somewhere viewers know. It is funny
  because of the reactions and the twists, never because someone is hurt, truly scared or humiliated, and every
  prank has a concrete, specific detail (never just "something weird").
- Each chapter has its own reveal, its prank's twist, marked "reveal": true, a line or two before the chapter ends.
- Something changes on every line: a different speaker, a different face, or an action. A laugh every two or three
  lines.
Each line is 2 to 12 spoken words and gives:
- "who": exactly one cast name above, spelled the same.
- "say": the spoken words.
- "face", exactly one of: {faces}.
- "tone": how it is said, fitting the face: excited, shout for shock or rage, whisper for plotting, sarcastic,
  nervous when caught out, deadpan, normal. Exactly one of: {tones}.
- "do": the action that acts the line out: walk_in when someone arrives, walk_out when they leave, point to accuse,
  facepalm when it clicks, shrug to play innocent, laugh when cracking up, think when scheming, sneak when setting a
  prank up, pull or push at something (showing it as the line's prop), none when the face says it all. Exactly one
  of: {actions}.
- "sfx": one on line 1 and on each reveal, 1 to 3 on other big beats; most lines have "" for none. Exactly one of:
  {sfx}.
- "where": one of the location names.
- "show": a prop name when the line names that thing, points at it or reacts to it, else "". A prop that would give
  a twist away is first shown on its reveal line.
- "reveal": true on each chapter's reveal line, false on every other."""

LANTERN_LINE = '{"say": "...", "face": "...", "do": "...", "sfx": "", "where": "...", "show": "", "reveal": false}'
SKIT_LINE = ('{"who": "...", "say": "...", "face": "...", "tone": "...", "do": "...", "sfx": "", "where": "...", '
             '"show": "", "reveal": false}')

REWORK = """

A draft of this episode broke these rules:
{failed}
Rewrite it so every rule above holds, keeping its story, its days and its best moments. Return the whole episode.
Draft:
{draft}"""

# Lantern's facts check. Not pipeline.FACT_CHECK: that one rewrites a Short by the Shorts' rules (a 7-word hook, no
# reveal in the first half), which an episode breaks by design.
FACTS_PROMPT = """Check the facts of an episode of "{title}", narrated to "you", the viewer, in the second person: you
live the legend where and when it happened.
- What you go through (what you see, hear, feel and do) is the episode's own survival story, framed as you living the
  legend: it is allowed, and it is no claim.
- Every real-world fact said as true is a claim: a name, date, place, number, what witnesses reported, what
  investigators said and how sure they were. It must be exactly what the article below says, and a report or a theory
  stays one, never told as proven.
List every claim the article doesn't support or contradicts: the episode's exact words, and the fix (what the article
says, or "cut it" when it says nothing).
Also list in "tragedies" the exact words of every place the episode tells, or builds to, a real death, disaster or
tragedy (people killed, a collapse, a crash, a drowning), even one the article tells: an episode never does.
Return only JSON shaped like:
{{"problems": [{{"claim": "the episode's exact words", "fix": "what the article says"}}], "tragedies": ["the
episode's exact words"]}}, with "problems": [] when every claim holds and "tragedies": [] when it tells none.

The article:
{article}

The episode's title, description, chapters and tags, then its spoken lines:
{said}"""


def words_per_second(lantern: bool) -> float:
    """The rate an episode's lines are voiced at: Lantern's narrator is always Pocket's (voices.engine); Roommate Wars'
    cast clips are SKIT_VOICE_ENGINE's, Chatterbox's skit.WORDS_PER_SECOND unless that is pocket."""
    import voices
    return POCKET_WPS if lantern or getattr(voices.engine(), "name", "") == "pocket" else skit.WORDS_PER_SECOND


def word_range(rate: float) -> tuple[int, int]:
    """The spoken words that fill MIN_S-MAX_S at rate words a second, rounded inward to hundreds: (1300, 1500) at 2.6,
    (1500, 1800) at Pocket's 3.1."""
    return math.ceil(MIN_S * rate / 100) * 100, math.floor(MAX_S * rate / 100) * 100


def load_season(folder: Path) -> dict:
    """The season as write_episode, rework_episode and episode_checks take it: season.json plus its article's text
    (source.txt, "" for Roommate Wars) as "source_text". Only for reading: season.json never holds the text."""
    return {**series.load(folder), "source_text": p.job_source(folder)}


def _named(value) -> dict[str, str]:
    return {str(k): str(v) for k, v in value.items()} if isinstance(value, dict) else {}


def parse_episode(raw: str, kind: str, cast: dict) -> dict:
    """Gemini's episode JSON, checked and flattened: its cold open, chapters and closing become one list of
    skit-format lines (skit.parse_line's rules and fallbacks), each with its "chapter" (0 the cold open, 1..k the
    chapters, k+1 the closing) and "narrated" (every Lantern line: the narrator says it, "You" acts it). day_range
    comes from the chapters' days. A ValueError when there's no episode to make: no title or summary, not 4-6
    chapters, a chapter with no day or title, a part with no lines, a speaker not in the cast, a line with no words,
    or under half the length (a reply cut short). Each chapter's "mood" picks its music: Lantern's a pipeline.MOODS
    word ("mystery" for any other), Roommate Wars' always "comedy"."""
    data = json.loads(series.FENCE.sub("", raw))
    if not isinstance(data, dict) or not isinstance(data.get("title"), str) or not data["title"].strip():
        raise ValueError("missing title")
    text = {k: data[k].strip() if isinstance(data.get(k), str) else "" for k in ("description", "thumb", "summary")}
    if not text["summary"]:
        raise ValueError("no summary for the next episode to pick up from")
    chapters = data.get("chapters")
    if not isinstance(chapters, list) or not 4 <= len(chapters) <= 6:
        raise ValueError(f"{len(chapters) if isinstance(chapters, list) else 'no'} chapters, not 4 to 6")
    lantern = kind == "shorts"
    heads, parts = [], [("the cold open", data.get("cold_open"))]
    for c, chapter in enumerate(chapters, 1):
        chapter = chapter if isinstance(chapter, dict) else {}
        day, title = re.search(r"\d+", str(chapter.get("day", ""))), chapter.get("title")
        if not day or not isinstance(title, str) or not title.strip():
            raise ValueError(f"chapter {c} has no day or title")
        mood = chapter.get("mood")  # list(): Gemini may send anything, and only == compares a list
        heads.append({"day": f"DAY {int(day[0])}", "title": title.strip(),
                      "mood": "comedy" if not lantern else mood if mood in list(p.MOODS) else "mystery"})
        parts.append((f"chapter {c}", chapter.get("lines")))
    parts.append(("the closing", data.get("closing")))
    places, props = _named(data.get("locations")), dict(list(_named(data.get("props")).items())[:10])
    lines = []
    for c, (name, part) in enumerate(parts):
        if not isinstance(part, list) or not part:
            raise ValueError(f"{name} has no lines")
        for line in part:
            if lantern and isinstance(line, dict):
                line = {**line, "who": series.HERO.name}  # every Lantern line is the narrator's, acted by "You"
            lines.append({**skit.parse_line(line, len(lines) + 1, cast, places, props), "chapter": c,
                          "narrated": lantern})
    words = sum(len(l["say"].split()) for l in lines)
    if sum(skit.estimate_seconds(l["say"]) for l in lines) < MIN_S / 2:
        raise ValueError(f"only {words} words, cut short")
    days = [int(h["day"].split()[1]) for h in heads]
    lo, hi = min(days), max(days)
    tags = data.get("tags")
    return {"title": data["title"].strip(), **text,
            "tags": [t for t in tags if isinstance(t, str)] if isinstance(tags, list) else [],
            "day_range": f"Day {lo}" if lo == hi else f"Day {lo}-{hi}", "locations": places, "props": props,
            "chapters": heads, "lines": lines}


def _cold_open(job: str) -> str:
    """The words of an earlier episode's cold open, from its job's script; "" when the job is gone."""
    try:
        ep = json.loads((p.JOBS / job / SCRIPT).read_text(encoding="utf-8"))
        return " ".join(l["say"] for l in ep["lines"] if l["chapter"] == 0)
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def _prompt(season: dict, n: int, cast: dict, kind: str) -> str:
    """EPISODE_PROMPT for episode n of the season, with Lantern's article after it. A ValueError, before any Gemini
    call, for an episode past the season's end or a Lantern season without its article (load_season reads it)."""
    lantern, planned = kind == "shorts", season["episodes_planned"]
    if not 1 <= n <= planned:
        raise ValueError(f"the season has episodes 1 to {planned}, not {n}")
    article = season.get("source_text", "").strip() if lantern else ""
    if lantern and not article:
        raise ValueError(f"{season['title']!r} has no article text (source.txt) to keep its facts to")
    before = sorted((e for e in season["episodes"] if e["n"] < n), key=lambda e: e["n"])
    day = max((int(d) for e in before for d in re.findall(r"\d+", e["day_range"])), default=0) + 1
    opens = [f"   - Ep. {e['n']}: “{said}”" for e in before if (said := _cold_open(e["job"]))]
    shapes = LANTERN_HOOKS if lantern else SKIT_HOOKS
    hook = shapes[(random.Random(season["title"]).randrange(len(shapes)) + n) % len(shapes)]
    ch = next(c for c in channels.CHANNELS.values() if c.kind == kind)
    finale = n == planned
    on = {name: m for name, m in cast.items() if name in season["hero"]} or cast
    who = (f"On screen: {series.HERO_ROLE}." if lantern else
           "The cast on screen this season, the only ones who speak:\n" + "\n".join(
               f"- {name}: {m.role}" if getattr(m, "role", "") else f"- {name}" for name, m in on.items()))
    prompt = EPISODE_PROMPT.format(
        n=n, planned=planned, title=season["title"], minutes=f"{MIN_S // 60} to {MAX_S // 60}", channel=ch.name,
        audience=p.AUDIENCE if lantern else f"teen and adult {p.AUDIENCE}, uploaded as not made for kids",
        premise=season["premise"], story=series.LANTERN_STORY if lantern else series.SKIT_STORY,
        moment="most dangerous or strangest" if lantern else "strangest or most heated",
        cast=who, so_far="\n".join(f"- Ep. {e['n']} ({e['day_range']}): {e['summary']}" for e in before)
        or "- Nothing yet: this is the first episode. Set the season up: who, where, and what is at stake.",
        arc=season["arc"][n - 1],
        next="This is the season finale." if finale else
        f"Next, Ep. {n + 1}: {season['arc'][n]} Don't tell it here: lead into it.",
        hook_s=HOOK_S, hook=hook, cold_opens="\n".join(opens) or "   - (none yet)", day=day,
        opens=(f'Each chapter\'s first line says its day, like "Day {day}. The fog came in at noon."' if lantern else
               f'Each chapter\'s first line is its card, said by one of the cast like an announcer, exactly like '
               f'"Prank War, Day {day}." with that chapter\'s day.'),
        mood=f" Each chapter's \"mood\" picks its music, exactly one of: {', '.join(p.MOODS)}." if lantern else "",
        mood_key=' "mood": "...",' if lantern else "",
        final=(f"This is the season finale: the last chapter closes the season's arc ("
               f"{'you get out of the legend alive' if lantern else 'the war ends, with a last twist'}), and only it "
               "may end on its answer.") if finale else
        "The last chapter ends on the episode's biggest cliffhanger, leading into the next episode without telling it.",
        ask=" for the next season" if finale else f' and watch Episode {n + 1}, said as "Episode {n + 1}"',
        words="{:,} to {:,}".format(*word_range(words_per_second(lantern))),
        lines=(LANTERN_LINES.format(creature=season["creature"], faces=", ".join(FACES), actions=", ".join(ACTIONS),
                                    sfx=", ".join(SFX)) if lantern else
               SKIT_LINES.format(faces=", ".join(FACES), tones=", ".join(skit.TONES), actions=", ".join(ACTIONS),
                                 sfx=", ".join(SFX))),
        safe=series.LANTERN_SAFE if lantern else series.SKIT_SAFE,
        places="\n".join(f"  - {name}: {look}" for name, look in season["locations"].items()) or "  - (none yet)",
        props="the creature, a clue, a sign of it" if lantern else "a prank's props, its result, its twist",
        creature=" Any prop showing the creature has its description above, word for word, in its prompt."
        if lantern else "", tag=ch.name.replace(" ", ""), line=LANTERN_LINE if lantern else SKIT_LINE)
    also = " What you go through is your own story there, never history."
    return prompt + (p.ARTICLE_NOTE.format(also=also, source=article) if lantern else "")


def _written(prompt: str, kind: str, cast: dict) -> dict:
    """Gemini's episode for prompt; a broken reply gets one more try, then its ValueError stands."""
    for retry in (True, False):
        try:
            return parse_episode(p.gemini(prompt, json_mode=True, timeout=WRITE_S), kind, cast)
        except ValueError:
            if not retry:
                raise


def write_episode(season: dict, n: int, cast: dict, kind: str) -> dict:
    """Episode n of the season (as load_season gives it), written by Gemini."""
    return _written(_prompt(season, n, cast, kind), kind, cast)


def _draft(ep: dict) -> dict:
    """ep in the shape EPISODE_PROMPT asks for, for a rework."""
    keep = ("who", "say", "face", "tone", "do", "sfx", "where", "show", "reveal")

    def part(c: int) -> list[dict]:
        return [{k: l[k] for k in keep} for l in ep["lines"] if l["chapter"] == c]
    return {**{k: ep[k] for k in ("title", "description", "tags", "thumb", "summary", "locations", "props")},
            "cold_open": part(0), "chapters": [{**h, "lines": part(c)} for c, h in enumerate(ep["chapters"], 1)],
            "closing": part(len(ep["chapters"]) + 1)}


def rework_episode(ep: dict, season: dict, n: int, cast: dict, kind: str, failed: list[str]) -> dict:
    """A rewrite of ep by the same brief that fixes the checks it failed (failed: their messages)."""
    notes = "\n".join(f"- {msg}" for msg in failed)
    return _written(_prompt(season, n, cast, kind) + REWORK.format(
        failed=notes, draft=json.dumps(_draft(ep), ensure_ascii=False)), kind, cast)


def as_skit(ep: dict) -> dict:
    """The episode as a skit, for skit_video and skit_motion: its lines keep "chapter" and "narrated"."""
    return {"lines": ep["lines"], "locations": ep["locations"], "props": ep["props"], "title": ep["title"]}


SKIP = {"you", "your", "i", "day", "days", "ep", "episode"} | p.NOT_NAMES  # capitalized words that name no one


FILLER = {"about", "after", "again", "before", "being", "could", "every", "never", "other", "their", "there",
          "these", "those", "under", "until", "where", "which", "while", "would", "still", "something", "someone"}


def _names(last: dict, season: dict) -> list[tuple[str, int]]:
    """What the last episode's summary brings in for the next to pick up, each with its re flags: the season's places
    it mentions (any case), then its capitalized words but each sentence's first (case kept), less any the title,
    premise, arc, hero or an earlier summary already names: they come back anyway, so only what is new counts. Nothing
    new: the summary's content words (5+ letters, any case), less the known ones unless that leaves none. [] when it
    has none at all: the check then fails, never passing on nothing."""
    summary = last["summary"]
    old = " ".join([season["title"], season["premise"], *season["arc"], *season["hero"],
                    *(e["summary"] for e in season["episodes"] if e["n"] < last["n"])]).lower()
    known = SKIP | set(re.findall(r"[a-z]+", old))
    places = [(pl, re.I) for pl in season["locations"] if re.search(rf"\b{re.escape(pl)}\b", summary, re.I)
              and pl.lower() not in old]
    words = [w for s in p.split_sentences(summary) for w in re.findall(r"[A-Za-z]+", s)[1:]
             if w[0].isupper() and w.lower() not in known]
    new = places + [(w, 0) for w in dict.fromkeys(words)]
    content = [w for w in dict.fromkeys(w.lower() for w in re.findall(r"[A-Za-z]{5,}", summary))
               if w not in SKIP | FILLER]
    return new or [(w, re.I) for w in [w for w in content if w not in known] or content]


@functools.lru_cache(maxsize=8)
def _problems(said: str, article: str, title: str) -> tuple[tuple[tuple[str, str], ...], tuple[str, ...]]:
    """Gemini's verdict on the episode's facts: the (claim, fix) pairs the article doesn't back, () when all hold,
    and, from the same request, the words that tell a real tragedy. Raises on a Gemini error or a broken reply, and
    lru_cache keeps only what returns, so a failed check asks again."""
    # ponytail: an in-process cache, so the job page's checks don't ask Gemini on every view; a restart asks again
    data = json.loads(series.FENCE.sub("", p.gemini(FACTS_PROMPT.format(title=title, article=article, said=said),
                                                    json_mode=True)))
    if not isinstance(data, dict) or not isinstance(data.get("problems"), list):
        raise ValueError("no problems list")
    told = data.get("tragedies")
    return (tuple((str(x.get("claim", "")).strip(), str(x.get("fix", "")).strip()) if isinstance(x, dict)
                  else (str(x).strip(), "") for x in data["problems"]),
            tuple(str(x).strip() for x in told if str(x).strip()) if isinstance(told, list) else ())


def episode_checks(ep: dict, season: dict, n: int, seconds: list[float] | None = None) -> list[tuple[bool, str]]:
    """The episode's rules, (passed, message) each, in this order: hook, cliffhangers, continuity (what is new in the
    last episode), length, ending, ad-safe words, on Lantern (narrated lines) no real tragedy (series.TRAGEDY), days
    that only go forward (from past the last episode's), the title's capitals (title_checks'), on Lantern the share of
    lines showing a prop, and for a season with a source article its facts, Gemini's verdict against the article
    (load_season's "source_text") with any tragedy it tells, always last. The ad-safe, tragedy and facts checks read
    what is uploaded with it too: title, description, thumbnail, chapter titles and tags. seconds is each line's length
    (estimated from its words at its engine's rate, words_per_second, when None); lines are skit.GAP apart. The finale
    ends the season: its last chapter may close the arc, and it promises no next episode."""
    lines = ep["lines"]
    lantern = any(l.get("narrated") for l in lines)
    rate = words_per_second(lantern)
    seconds = [max(0.8, len(l["say"].split()) / rate) for l in lines] if seconds is None else seconds
    total = sum(seconds) + skit.GAP * (len(lines) - 1)
    said = "\n".join(l["say"] for l in lines)
    finale = n >= season["episodes_planned"]

    first = lines[0]
    hook = ((False, f"Hook: line 1 has a {first['face']} face; make it shocked, scared or angry")
            if first["face"] not in HOOK_FACES else
            (False, "Hook: line 1 stands still; give it an action (jump, fall, shake, hands_up)")
            if first["do"] == "none" else
            (False, f"Hook: line 1 takes {seconds[0]:.0f} s; say it within {HOOK_S} s")
            if seconds[0] > HOOK_S else
            (True, f"Hook: a {first['face']} face and a {first['do']} in the first {seconds[0]:.0f} s"))

    k = len(ep["chapters"])
    ends = {l["chapter"]: l for l in lines}  # each part's last line
    spoiled = [c for c in range(k if finale else k + 1) if c in ends and ends[c]["reveal"]
               and not re.search(r"\?\W*$", ends[c]["say"])]
    # Without a marked reveal, "the last line isn't the reveal" proves nothing: each chapter marks its answer.
    unmarked = [c for c in range(1, k + 1) if not any(l["reveal"] for l in lines if l["chapter"] == c)]
    where = (lambda c: "the cold open" if c == 0 else f"chapter {c} ({ep['chapters'][c - 1]['day']})")
    cliff = ((False, f"Cliffhanger: {where(spoiled[0])} ends on its reveal; end it on a question or something held "
                     "back, with the reveal a line or two before") if spoiled else
             (False, f"Cliffhangers: {where(unmarked[0])} marks no reveal; mark the line that answers its question "
                     "\"reveal\": true, a line or two before it ends on something held back") if unmarked else
             (True, "Cliffhangers: every chapter ends on a question or something held back"))

    last = max((e for e in season["episodes"] if e["n"] < n), key=lambda e: e["n"], default=None)
    names = _names(last, season) if n > 1 and last else []
    hit = next((w for w, flags in names if re.search(rf"\b{re.escape(w)}\b", said, flags)), None)
    continuity = ((True, f"Continuity: Ep. {n} has nothing before it to pick up") if n == 1 or not last else
                  (False, f"Continuity: Ep. {last['n']}'s summary names nothing this one can pick up; write the "
                          "next episode from one that names who and where") if not names else
                  (True, f"Continuity: picks up “{hit}” from Ep. {last['n']}") if hit else
                  (False, f"Continuity: nothing from Ep. {last['n']} comes back; name a person or place from its "
                          f"summary ({', '.join(w for w, _ in names[:4])})"))

    words, clock = len(said.split()), f"{int(total // 60)}:{int(total % 60):02d}"
    length = ((True, f"Length: {clock}, {words:,} words") if MIN_S <= total <= MAX_S else
              (False, f"Length: {clock} ({words:,} words); make it {MIN_S // 60} to {MAX_S // 60} minutes, about "
                      "{:,} to {:,} words".format(*word_range(rate))))

    end = lines[-1]["say"]
    named = re.search(rf"\b(?:Ep\.?|Episode) {n + 1}\b", end, re.I)
    asks = skit.SUBSCRIBE.search(end) and not re.search(r"\bfollow\b", end, re.I) and bool(named) != finale
    ending = ((True, "Ending: asks to subscribe" + ("" if finale else f" and watch Ep. {n + 1}")) if asks else
              (False, "Ending: the finale's last line asks to subscribe, never to follow, and promises no next "
                      "episode; like “Subscribe for the next season.”") if finale else
              (False, f"Ending: the last line asks to subscribe and watch Ep. {n + 1}, never to follow; like "
                      f"“Subscribe, and watch Episode {n + 1}.”"))

    # what gets uploaded with it is checked as its words are: the title, description, thumbnail, chapters and tags
    meta = "\n".join([f"Title: {ep['title']}", f"Description: {ep['description']}", f"Thumbnail: {ep['thumb']}",
                      "Chapters: " + "; ".join(c["title"] for c in ep["chapters"]), "Tags: " + ", ".join(ep["tags"])])
    flagged = p.ad_flags(f"{meta}\n{said}")
    ad = (not flagged, f"Ad-safe: {', '.join(flagged)} can limit ads; say it plainly or cut it" if flagged else
          "Ad-safe: no words that limit ads")
    told = sorted({m.lower() for m in series.TRAGEDY.findall(f"{meta}\n{said}")})
    tragedy = (not told, f"Tragedy: {', '.join(told)} tells a real death or disaster; leave it out, even where the "
               "article has it" if told else "Tragedy: no real deaths or disasters")
    days = [int(c["day"].split()[1]) for c in ep["chapters"]]
    back = next((c for c in range(1, len(days)) if days[c] <= days[c - 1]), None)
    before = max((int(d) for e in season["episodes"] if e["n"] < n for d in re.findall(r"\d+", e["day_range"])),
                 default=0)  # the last day the episodes before it reached
    order = ((False, f"Days: chapter 1 is {ep['chapters'][0]['day']}, not after Day {before}, where the episode "
                     "before ended; start on a later day") if days[0] <= before else
             (True, "Days: each chapter is a later day") if back is None else
             (False, f"Days: chapter {back + 1} is {ep['chapters'][back]['day']}, not after chapter {back}'s "
                     f"{ep['chapters'][back - 1]['day']}; make each chapter a later day"))
    caps_ok, caps = p.title_checks(ep["title"])[-1]  # its all-caps rule
    title = (caps_ok, f"Title: {caps}" + ("" if caps_ok else "; write it in normal capitals"))
    checks = [hook, cliff, continuity, length, ending, ad] + ([tragedy] if lantern else []) + [order, title]
    if lantern:  # the eye kept busy: a hero close-up never holds for minutes
        share = sum(bool(l["show"]) for l in lines) / len(lines)
        checks.append((share >= PROP_SHARE, f"Props: {share:.0%} of the lines show one" + (
            "" if share >= PROP_SHARE else f"; show a prop on at least {PROP_SHARE:.0%}, reusing the episode's own")))

    if season.get("source"):
        checks.append(_facts(f"{meta}\n\n{said}", season))
    return checks


def _facts(said: str, season: dict) -> tuple[bool, str]:
    """Lantern's facts check: a pass only on Gemini's real verdict that every claim matches the article."""
    article = season.get("source_text", "").strip()
    if not article:
        return False, "Facts: the season's article (source.txt) is missing, so nothing can be checked"
    try:
        problems, tragedies = _problems(said, article, season["title"])
    except Exception:  # quota, Gemini down, a cut-off or broken reply: unchecked is never a pass
        return False, "Facts: couldn't be checked (Gemini error or a broken reply); press Fix all or retry later"
    if not problems and not tragedies:
        return True, f"Facts: what it names matches the article “{season['source']}”"
    notes = "; ".join(f"“{claim}”: {fix}" if fix else f"“{claim}”" for claim, fix in problems[:3])
    told = "; ".join(f"“{t}”" for t in tragedies[:2])
    return False, ("Facts: " + "; and ".join(x for x in (
        f"the article doesn't back {notes}" + (f" (and {len(problems) - 3} more)" if len(problems) > 3 else "")
        if problems else "", f"it tells a real death or disaster: {told}" if tragedies else "") if x)
        + "; keep to the article, never tell a real tragedy, and tell the rest as you living the legend")
