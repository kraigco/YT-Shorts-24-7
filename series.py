"""Seasons of long-form episodes (docs/superpowers/specs/2026-10-31-long-form-episodes-design.md, "Season and
episode"): one 6-8 episode story arc per channel in <channel folder>/seasons/<slug>/season.json, with its hero, its
places and the story so far, which each next episode is written from. Lantern seasons are "Survive the <legend>",
told to "you" and kept to the legend's Wikipedia article (source.txt); Roommate Wars seasons are a "Prank War"."""
import json
import os
import re
from pathlib import Path

import analytics
import channels
import pipeline as p
import skit
from stickman import Character

HERO = Character("You", "beanie", (0.36, 0.42, 0.5), holds="lantern")  # Lantern's hero: the viewer, told as "you"
HERO_ROLE = "you, the viewer, a stickman in a beanie carrying a lantern"
FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$")

LANTERN_IDEAS = """Suggest {n} seasons for Lantern Tales' series of 8 to 10 minute animated episodes, for
""" + p.AUDIENCE + """: {niche}.
- Each season is "Survive the <legend>": one legend lived over 6 to 8 episodes by "you", the viewer, set where and
  when the legend happened. The title is exactly "Survive the <legend's name>".
- Pick legends with a strong hook and enough documented sightings, reports and strange detail for a whole season,
  known enough that people search for them.
{signals}- No murders, violent crime or gore (they limit ads), no suicide, abuse or deaths of children, no living
  private people, nothing needing health, financial or legal advice, and no legend whose story is a real death,
  disaster or tragedy (a collapse, a crash, people drowned): the season never tells one.
- Each legend must have its own English Wikipedia article about that exact legend (not just about a place or
  person in it); give the article's exact title.
- None of these seasons, which are already made, in any wording:
{avoid}
The premise is one or two sentences saying where and when you are and what you must survive.
Best first: the season viewers are most likely to watch to the end, episode after episode, leads.
Return only JSON shaped like:
[{{"title": "Survive the <legend>", "premise": "...", "source": "exact article title"}}]"""

SKIT_IDEAS = """Suggest {n} seasons for Roommate Wars' series of 8 to 10 minute animated episodes, for teen and adult
""" + p.AUDIENCE + """: {niche}.
The cast, who play every episode:
{cast}
- Each season is a "Prank War": one running prank war between the cast over 6 to 8 episodes. Every episode
  escalates it, every prank gets its payback, alliances form and break, and the last episode ends the war. The
  title is "Prank War: <what it is fought over>".
- Every prank is harmless and relatable, somewhere viewers know (an apartment, an office, a classroom).
- Never dangerous or cruel: no injuries, fire, electricity, weapons, fake emergencies, fake police or fake deaths,
  nothing done to food or medicine someone takes, no broken or stolen belongings, no jokes about anyone's body, money
  or a group of people. Advertiser-friendly: no swearing, sexual content, drugs or alcohol.
{signals}- None of these seasons, which are already made, in any wording:
{avoid}
The premise is one or two sentences saying what starts the war and who is on which side.
Best first: the season viewers are most likely to watch to the end, episode after episode, leads.
Return only JSON shaped like:
[{{"title": "Prank War: ...", "premise": "..."}}]"""

SEASON_PROMPT = """Plan a season of a series of 8 to 10 minute animated episodes on the channel {channel}, for
{audience}: {niche}.
The season: {title}. {premise}
{story}
The cast, the only ones on screen:
{cast}
Write:
- "title" stays "{title}"; "premise" sets the season up in one or two sentences.
- "episodes_planned": 6 to 8, as many as the story needs to stay gripping to the end.
- "arc": exactly one line per planned episode, in order, saying what happens in it. Every episode ends on a
  cliffhanger that makes viewers need the next one, and the last one closes the arc.
- "hero": the cast names on screen this season, spelled as above.
- "locations": 2 to 4 places the first episodes happen in, each a short name and a background prompt for an image
  model: the empty place, no people, in plain physical words (like "small kitchen, white fridge, window over the
  sink, evening light").
- Advertiser-friendly: {safe}{article}
Return only JSON shaped like:
{{"title": "...", "premise": "...", "episodes_planned": 7, "hero": ["..."],{fields} "locations": {{"name": "prompt"}},
  "arc": ["..."]}}"""
LANTERN_STORY = """- It is "Survive the <legend>", told to "you": you, the viewer, live the legend where and when it
  happened. You are the only one on screen; what the article doesn't say is what you go through, never history."""
SKIT_STORY = """- It is a "Prank War": one running prank war between the cast that escalates every episode, with payback
  for every prank and alliances that form and break, until the last episode ends it. Every prank is harmless and
  relatable, somewhere viewers know."""
LANTERN_SAFE = ("no murders, violent crime or gore, no suicide, abuse or deaths of children, no living private "
                "people, and no real death, disaster or tragedy, even one the article tells: the story steps around it "
                "and never builds to one.")
SKIT_SAFE = ("no injuries, fire, electricity, weapons, fake emergencies, fake police or fake deaths, nothing done to "
             "food or medicine, no broken or stolen belongings, no jokes about anyone's body, money or a group of "
             "people, no swearing, sexual content, drugs or alcohol.")
# Real deaths, disasters and tragedies: never told in an episode, even when the article has them, nor in a season's
# premise or arc (parse_season). Lantern's only: on Roommate Wars "killed it" is comedy. The Shorts keep
# pipeline.AD_RISK as it is.
TRAGEDY = re.compile(r"\b(death|deaths|die|dies|dying|died|dead|perished|fatal|toll|victims?|killed|collapsed?|"
                     r"disasters?|traged(?:y|ies)|drowned|crash(?:es|ed)?)\b", re.IGNORECASE)
CREATURE = """ "creature" is the legend's creature or thing, one fixed description for every picture of it, exactly
as the article describes it: its size, body and build, colors, any clothing-like folds or covering, its hands and its
head, never a human or muscular body unless the article says so. "source" is the article's title: {title}."""


def seasons_dir(key: str) -> Path:
    return channels.get(key).folder / "seasons"


def load(folder: Path) -> dict:
    return json.loads((folder / "season.json").read_text(encoding="utf-8"))


def save(folder: Path, data: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "season.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def cast(key: str) -> dict:
    """Who plays the channel's episodes, as skit.load_cast gives them: Lantern's hero in its narrator's voice
    (VOICE_FILE), Roommate Wars' cast.json."""
    if channels.get(key).kind == "skit":
        return skit.load_cast(channels.get(key).folder / "cast.json")
    return {HERO.name: skit.Member((HERO, os.environ["VOICE_FILE"]))}


def parse_season(raw: str, kind: str) -> dict:
    """Gemini's season JSON, checked, as a new season: no episodes made, no playlist yet. A ValueError when the
    episodes couldn't be written from it: no title or premise, other than 6-8 planned episodes, fewer arc lines than
    episodes, a hero who isn't in the channel's cast, (Lantern) no creature or source article, or a premise or arc
    with words that limit ads (pipeline.AD_RISK) or, on Lantern, tell a real tragedy (TRAGEDY)."""
    data = json.loads(FENCE.sub("", raw))
    if not isinstance(data, dict):
        raise ValueError("not a season")
    lantern = kind == "shorts"
    text = ("title", "premise") + (("creature", "source") if lantern else ())
    for k in text:
        if not isinstance(data.get(k), str) or not data[k].strip():
            raise ValueError(f"no {k}")
    planned = data.get("episodes_planned")
    if type(planned) is not int or not 6 <= planned <= 8:
        raise ValueError(f"{planned!r} episodes planned, not 6 to 8")
    arc = data.get("arc")
    arc = [a.strip() for a in arc if isinstance(a, str) and a.strip()] if isinstance(arc, list) else []
    if len(arc) < planned:
        raise ValueError(f"the arc has {len(arc)} lines for {planned} episodes")
    told = " ".join([data["premise"], *arc[:planned]])
    hits = p.ad_flags(told) + (sorted({m.lower() for m in TRAGEDY.findall(told)}) if lantern else [])
    if hits:  # as a broken reply: create asks once more
        raise ValueError(f"the premise or arc tells {', '.join(hits)}: no real tragedy, nothing that limits ads")
    names = [HERO.name] if lantern else list(cast("skits"))  # Lantern's names only: its voice needs no VOICE_FILE here
    hero = data.get("hero")
    if not isinstance(hero, list) or not hero or any(h not in names for h in hero):
        raise ValueError(f"hero {hero!r} is not from the cast ({', '.join(names)})")
    places = data.get("locations")
    places = {str(k): str(v) for k, v in places.items()} if isinstance(places, dict) else {}
    return {"title": data["title"].strip(), "premise": data["premise"].strip(), "episodes_planned": planned,
            "hero": hero, "creature": data["creature"].strip() if lantern else "",
            "source": data["source"].strip() if lantern else "", "locations": places, "arc": arc[:planned],
            "episodes": [], "playlist_id": ""}


def current(key: str) -> Path | None:
    """The channel's season being made: the newest with episodes still to make; None when every season is finished,
    so the dashboard offers a new one."""
    # ponytail: newest = last saved (record touches it); only matters if two seasons are ever open at once
    for f in sorted(seasons_dir(key).glob("*/season.json"), key=lambda f: f.stat().st_mtime, reverse=True):
        data = load(f.parent)
        if len(data["episodes"]) < data["episodes_planned"]:
            return f.parent
    return None


def _niche(ch: channels.Channel) -> str:
    """The channel's niche as the dashboard set it (niche.txt), or its default."""
    f = channels.niche_file(ch)
    niche = " ".join(f.read_text(encoding="utf-8").split()).rstrip(".") if f.exists() else ""
    return niche or (skit.DEFAULT_NICHE if ch.kind == "skit" else p.DEFAULT_NICHE)


def _cast_lines(ch: channels.Channel) -> str:
    if ch.kind == "skit":
        return "\n".join(f"- {name}: {m.role}" for name, m in cast(ch.key).items())
    return f"- {HERO.name}: {HERO_ROLE}"


def propose(key: str, n: int = 3) -> list[dict]:
    """Up to n season premises from Gemini, best first, each {"title", "premise", "source"}, from the channel's niche,
    today's top US searches and viewers' comments on rival Shorts (cached, as Suggest uses them). source is the
    legend's Wikipedia article (Lantern; "" for skits): a legend without one is dropped, since a season told as fact
    needs its record."""
    ch = channels.get(key)
    lantern = ch.kind == "shorts"
    hot = p.trending_searches()
    signals = ("- Today's top US Google searches: " + "; ".join(hot) + ". When a season fits one of them naturally, "
               "favor it; never force a link.\n") if hot else ""
    signals += p.asked_block(analytics.rival_comments(ch.key))
    avoid = "\n".join(f"- {load(f.parent)['title']}" for f in seasons_dir(key).glob("*/season.json")) or "- (none)"
    prompt = (LANTERN_IDEAS if lantern else SKIT_IDEAS).format(n=n * 2, niche=_niche(ch), signals=signals,
                                                                avoid=avoid, cast=_cast_lines(ch))
    items = json.loads(FENCE.sub("", p.gemini(prompt, json_mode=True)))
    picks = []
    for item in items if isinstance(items, list) else []:
        item = item if isinstance(item, dict) else {}
        pick = {k: item[k].strip() if isinstance(item.get(k), str) else "" for k in ("title", "premise", "source")}
        if not lantern:
            pick["source"] = ""
        if pick["title"] and pick["premise"] and (pick["source"] or not lantern):
            picks.append(pick)
    if lantern:
        real = p.wikipedia_titles([pick["source"] for pick in picks])
        picks = [{**pick, "source": real[pick["source"]]} for pick in picks if pick["source"] in real]
    return picks[:n]


def create(key: str, pick: dict) -> Path:
    """Gemini writes the picked premise's season (one retry on a broken reply), saved in a new folder named after its
    title. A Lantern season needs its legend's Wikipedia article first, saved as source.txt for the episodes' fact
    check: without one it is a ValueError, never a season with no facts."""
    ch = channels.get(key)
    lantern, article = ch.kind == "shorts", ""
    if lantern:
        asked = str(pick.get("source") or "").strip()
        source = p.wikipedia_titles([asked]).get(asked) if asked else None
        article = p.source_text(source) if source else ""  # "" too for a disambiguation page or when offline
        if not article:
            raise ValueError(f"no Wikipedia article to follow for {asked or pick.get('title')!r}")
    prompt = SEASON_PROMPT.format(
        channel=ch.name, audience=("" if lantern else "teen and adult ") + p.AUDIENCE, niche=_niche(ch),
        title=pick.get("title", ""), premise=pick.get("premise", ""), story=LANTERN_STORY if lantern else SKIT_STORY,
        cast=_cast_lines(ch), safe=LANTERN_SAFE if lantern else SKIT_SAFE,
        article=p.ARTICLE_NOTE.format(also=CREATURE.format(title=source), source=article) if lantern else "",
        fields=' "creature": "...", "source": "...",' if lantern else "")
    for retry in (True, False):
        try:
            data = parse_season(p.gemini(prompt, json_mode=True), ch.kind)
            break
        except ValueError:
            if not retry:
                raise
    if lantern:
        data["source"] = source  # the checked title, whatever Gemini spelled
    folder = seasons_dir(key) / p.slugify(data["title"])
    if (folder / "season.json").exists():
        raise ValueError(f"there is already a season {data['title']!r}")
    folder.mkdir(parents=True, exist_ok=True)
    if article:  # first: a season.json is a season, and a Lantern season is never without its facts
        (folder / "source.txt").write_text(article, encoding="utf-8")
    save(folder, data)
    return folder


def record(folder: Path, n: int, job: Path, day_range: str, summary: str, locations: dict | None = None) -> None:
    """Adds a made episode to the season's story so far, which the next one is written from. A remade episode n
    replaces its old entry, so a season never counts one twice. The places it adds (locations) join the season's, so
    the next episode reuses them by name; a place the season has keeps its own prompt."""
    data = load(folder)
    data["locations"] = {**(locations or {}), **data["locations"]}
    episodes = [e for e in data["episodes"] if e["n"] != n]
    episodes.append({"n": n, "job": job.name, "day_range": day_range, "summary": summary})
    data["episodes"] = sorted(episodes, key=lambda e: e["n"])
    save(folder, data)


def unrecord(folder: Path, job: Path) -> None:
    """Takes a rejected episode job out of the season's story so far, so the next one made is that number again,
    never written from a script that was thrown away. One that was never recorded leaves the file untouched (its
    time picks the season current() continues)."""
    data = load(folder)
    episodes = [e for e in data["episodes"] if e["job"] != job.name]
    if len(episodes) < len(data["episodes"]):
        save(folder, {**data, "episodes": episodes})


def season_of(job: Path) -> tuple[Path, dict]:
    """An episode job's season folder and season, from its episode.json marker ({"season": slug, "n": n})."""
    marker = json.loads((job / "episode.json").read_text(encoding="utf-8"))
    folder = seasons_dir(channels.job_channel(job).key) / marker["season"]
    return folder, load(folder)
