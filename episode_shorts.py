"""Shorts cut from a long-form episode (docs/superpowers/specs/2026-10-31-long-form-episodes-design.md, "Shorts from
each episode"): Gemini picks 2-3 moments of 30-45 s, each from a hook line to just before its chapter's reveal, and each
becomes a vertical Short job on the episode's channel. runner draws it by the skit path from the episode's own voices
and the season's pictures, and it closes on a "Full episode: <season> Ep. N" card (skit_motion.page's end_label)."""
import json
import shutil
from pathlib import Path

import channels
import episode
import episode_video
import pipeline as p
import series

MIN_S, MAX_S, MOST = 30, 45, 3  # a moment's length in seconds; the Shorts one episode makes at most

PICK_PROMPT = """Pick the moments of the episode "{title}" to cut into vertical YouTube Shorts that send viewers to the
full episode. Each moment is a run of consecutive lines below that:
- starts on a hook line: one that stops a viewer scrolling past on its own (a shock, a strange concrete detail, a
  burning question), never a day card, a recap or a quiet line;
- lasts {lo} to {hi} seconds: add up its lines' lengths;
- stays in one part and ends before that part's REVEAL line, so only the full episode answers its question.
Give 4 or 5 moments that don't overlap, best first: the ones viewers are most likely to watch to the end.
Return only JSON shaped like: {{"moments": [{{"first": 12, "last": 23}}]}}, first and last being line numbers below.

The lines (number. [part, length] words):
{lines}"""

POST_PROMPT = """Write the posts for {count} vertical YouTube Shorts on the channel {channel}, each cut from episode {n}
of "{title}": the moments below. Each stops before its answer, which viewers get in the full episode. For each:
- "title": under 55 characters, starting with two strong keywords people search for ({keywords}), then a curiosity
  hook: this moment's own question, in fresh words. The Shorts feed shows the first 40 characters, so the keywords and
  the hook's start fit there. No clickbait, all caps, emojis or hype words like amazing, incredible, insane or
  shocking.
- "description": 1 or 2 short, catchy sentences in the words people search, never the answer, then a short question
  viewers will want to answer in the comments. No hashtags, no links.
- "tags": 3 to 5 tags without the # sign: "{tag}" first, then ones these viewers follow and search.
- "thumb": 2 to 4 big words for the thumbnail from the moment's mystery, never its answer.
- "comment": the first comment the channel pins under it, to get viewers talking: one line under 120 characters, a
  question or playful choice viewers want to answer about this moment. At most one emoji; no hashtags, no links, no
  asking to like or subscribe, and not the description's own closing question.
Return only JSON shaped like: {{"posts": [{{"title": "...", "description": "...", "tags": ["..."], "thumb": "...",
"comment": "..."}}]}}, one post per moment, in their order.

{moments}"""
SHORTS = "shorts.json"  # an episode job's picked moments and the Short job made of each, so Retry makes only the rest
KEYWORDS = {"shorts": 'the legend\'s name and what it is, like "Bell Witch Haunting:" or "Bigfoot Sighting:"',
            "skit": 'like "Roommate Prank:" or "Office Prank:"'}


def _said(lines: list[dict]) -> list[str]:
    """Each line's words, with its speaker unless the narrator says it."""
    return [("" if ln.get("narrated") else f"{ln['who']}: ") + ln["say"] for ln in lines]


def pick_moments(ep: dict, times) -> list[tuple[int, int]]:
    """Gemini's best 2-3 moments of the episode (episode.parse_episode's; times: episode_video.timings), as (first,
    last) line indices: each MIN_S-MAX_S s, in one part (never the closing) and ending before that part's reveal, none
    overlapping a better one. A pick that breaks a rule is dropped; the closing isn't even offered."""
    lines, closing = ep["lines"], len(ep["chapters"]) + 1
    shown = [f"{i + 1}. [{'cold open' if ln['chapter'] == 0 else 'chapter ' + str(ln['chapter'])}, {b - a:.1f} s] "
             f"{said}" + (" (REVEAL)" if ln["reveal"] else "")
             for i, (ln, (a, b), said) in enumerate(zip(lines, times, _said(lines))) if ln["chapter"] != closing]
    data = json.loads(series.FENCE.sub("", p.gemini(PICK_PROMPT.format(
        title=ep["title"], lo=MIN_S, hi=MAX_S, lines="\n".join(shown)), json_mode=True)))
    moments, out = data.get("moments") if isinstance(data, dict) else None, []
    for m in moments if isinstance(moments, list) else []:
        try:
            first, last = int(m["first"]) - 1, int(m["last"]) - 1
        except (TypeError, KeyError, ValueError):
            continue
        part = lines[first]["chapter"] if 0 <= first <= last < len(lines) else closing
        reveal = next((i for i, ln in enumerate(lines) if ln["chapter"] == part and ln["reveal"]), len(lines))
        if (part != closing and lines[last]["chapter"] == part and last < reveal
                and MIN_S <= times[last][1] - times[first][0] <= MAX_S and all(last < a or b < first for a, b in out)):
            out.append((first, last))
    return out[:MOST]


def _posts(moments: list[list[dict]], title: str, n: int, ch: channels.Channel) -> list[dict]:
    """Gemini's title, description, tags, thumbnail words and pinned comment for a Short of each moment's lines, all in
    one request, by the Shorts' title rules. A ValueError, before any Short is made, unless every one has a title."""
    data = json.loads(series.FENCE.sub("", p.gemini(POST_PROMPT.format(
        count=len(moments), channel=ch.name, n=n, title=title, keywords=KEYWORDS[ch.kind],
        tag=ch.name.replace(" ", ""), moments="\n\n".join(f"Moment {k}:\n" + "\n".join(_said(lines))
                                                          for k, lines in enumerate(moments, 1))), json_mode=True)))
    posts = data.get("posts") if isinstance(data, dict) else None
    posts = [x for x in posts if isinstance(x, dict)] if isinstance(posts, list) else []
    if len(posts) != len(moments) or not all(isinstance(x.get("title"), str) and x["title"].strip() for x in posts):
        raise ValueError("no title for every Short")
    return [{"title": x["title"].strip(),
             **{k: x[k].strip() if isinstance(x.get(k), str) else "" for k in ("description", "thumb", "comment")},
             "tags": [t for t in x["tags"] if isinstance(t, str)] if isinstance(x.get("tags"), list) else []}
            for x in posts]


def _plan(job: Path) -> dict:
    """The episode's SHORTS, {"moments": [[first, last], ...], "made": {"first-last": short job}}; {} before a pick."""
    try:
        return json.loads((job / SHORTS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def missing(job: Path) -> bool:
    """The rendered episode still owes Shorts: its moments are not picked yet, or one has no Short made of it."""
    plan = _plan(job)
    return "moments" not in plan or any(f"{a}-{b}" not in plan.get("made", {}) for a, b in plan["moments"])


def make_shorts(job: Path) -> list[Path]:
    """A Short job per moment of the rendered episode job (pick_moments) with none made yet, each started at once:
    runner.advance takes it from script_ok by the skit path, from_episode.json ({"season", "n", "episode_job"}) naming
    the episode. The pick and each Short made are kept in SHORTS, so a Retry after a failure (Gemini's quota) makes only
    the missing ones. Two Gemini requests in all: the pick, then every post with its pinned comment (comment.txt, so
    the Short's phone kit asks Gemini nothing). A Short is on the episode's channel, its topic "<season> Ep. N: <first
    line>"; its skit.json the moment's lines (narrated kept), the places and props they use, _posts' text,
    "episode_label" and its chapter's music "mood"; lines/NN.wav byte copies of the episode's voices, from 01, with its
    lines/engine.txt (their credit); backgrounds/ and props/ the season's pictures it uses, only their drawn <name>.png:
    the 16:9 render's cover and soft copies beside them would fill a vertical frame wrong."""
    import runner  # not at the top: runner imports this module once an episode is made
    folder, season = series.season_of(job)
    n = json.loads((job / "episode.json").read_text(encoding="utf-8"))["n"]
    ep, ch = json.loads((job / episode.SCRIPT).read_text(encoding="utf-8")), channels.job_channel(job)
    wavs = [job / "lines" / f"{i:02d}.wav" for i in range(1, len(ep["lines"]) + 1)]

    def save() -> None:
        (job / SHORTS).write_text(json.dumps(plan), encoding="utf-8")
    if p.get_status(job) != "rendered":
        return []
    plan = _plan(job)
    if "moments" not in plan:
        plan = {"moments": [list(m) for m in pick_moments(ep, episode_video.timings(wavs, ep))], "made": {}}
        save()  # Gemini's answer, even none: a Retry never asks it again
    if not plan["moments"]:  # said in the episode's log (runner), never a silent nothing
        raise ValueError(f"no moment of {MIN_S}-{MAX_S} s that ends before its reveal")
    todo = [(a, b) for a, b in plan["moments"] if f"{a}-{b}" not in plan["made"]]
    made, posts = [], _posts([ep["lines"][a:b + 1] for a, b in todo], season["title"], n, ch) if todo else []
    for (first, last), post in zip(todo, posts):  # the posts first: a Gemini error leaves nothing half made
        if p.get_status(job) != "rendered":  # rejected (or remade) meanwhile: no Shorts of it
            break
        lines = ep["lines"][first:last + 1]
        places = {k: v for k, v in ep["locations"].items() if any(ln["where"] == k for ln in lines)}
        props = {k: v for k, v in ep["props"].items() if any(ln["show"] == k for ln in lines)}
        comment = post.pop("comment")
        short = p.new_job(f"{season['title']} Ep. {n}: {lines[0]['say']}", channel=ch.key, status=None)
        label, part = f"Full episode: {season['title']} Ep. {n}", lines[0]["chapter"]
        mood = ep["chapters"][part - 1]["mood"] if part else episode_video.AROUND[ch.kind][0]  # its chapter's music
        (short / "skit.json").write_text(json.dumps({**post, "locations": places, "props": props, "lines": lines,
                                                     "episode_label": label, "mood": mood},
                                                    ensure_ascii=False, indent=1), encoding="utf-8")
        (short / "lines").mkdir()
        for k, wav in enumerate(wavs[first:last + 1], 1):
            shutil.copyfile(wav, short / "lines" / f"{k:02d}.wav")
        if (used := job / "lines" / "engine.txt").exists():  # whose voices they are, for its credits
            shutil.copyfile(used, short / "lines" / used.name)
        for sub, names in (("backgrounds", places), ("props", props)):
            for name in names:  # one the season lacks is drawn by the skit path, vertically
                if (src := folder / sub / f"{p.slugify(name)}.png").exists():
                    (short / sub).mkdir(exist_ok=True)
                    shutil.copyfile(src, short / sub / src.name)
        if comment:  # runner.pin_comment's, from the same request
            (short / "comment.txt").write_text(" ".join(comment.split())[:150], encoding="utf-8")
        (short / "from_episode.json").write_text(json.dumps({"season": folder.name, "n": n, "episode_job": job.name}),
                                                  encoding="utf-8")
        if p.get_status(job) != "rendered":  # the episode was rejected while this one was being made
            p.set_status(short, "rejected")
            break
        p.set_status(short, "script_ok")  # seen by the dashboard now, whole
        plan["made"][f"{first}-{last}"] = short.name
        save()
        runner.start(runner.advance, short)
        made.append(short)
    return made
