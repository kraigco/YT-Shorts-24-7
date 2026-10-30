"""Lantern Tales' motion graphics: a HyperFrames page that motion.py records over the finished picture. 2-4-word
captions that pop in word by word with one amber key word each, the story's name catching like a lantern wick over
the hook, a lantern flare and a light sweep at each scene cut, and an end card from the last spoken "Subscribe"
(Lantern Tales, SUBSCRIBE pressed, the bell). page() builds it from what pipeline.render already has; it loads
nothing but assets/ (motion.project puts the script, the fonts and the base video there)."""
import html
import math
import re
from pathlib import Path

import pipeline as p

CAP_Y, CAP_W, CAP_FS = 1180, 860, 110  # caption band centre (61% down), line width, Oswald size
TOP_Y = 500  # a scene whose key spot is drawn low: its captions 26% down, below YouTube's top icons (as CAPTION_TOP)
END_CAP_Y, END_CAP_FS = 1345, 74  # the end card's own caption line
HOOK_Y, HOOK_W, HOOK_FS = 330, 860, 128  # the story's name, 17% down: in the hook image's dark top third (its
# prompt asks for one), above the head and clear of the captions; 48% sat on the first caption (Jersey Devil)
HOOK_LOW = 925  # when scene 1's captions moved to the top band: the name just above where they would have been
LINGER, PAUSE, FADE = 0.5, 0.15, p.FADE / 30  # s a chunk stays into a pause; a pause that breaks a chunk; clip dip
STOP = set("a an the of in on at to for from by with and or but as it its is was were be his her their my our "
           "your this that these those than then into onto over near just so".split())
NUMS = set("one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
           "seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred thousand "
           "million".split())
UNITS = {"foot", "feet"}
CREATURES = set("creature creatures beast monster apparition entity demon witch ghost spirit cryptid".split())
# Advance widths of the capitals in thousandths of an em at weight 700, measured in HyperFrames' Chrome. Any other
# character counts as a whole em, so a long word or name is sized to fit and never spills off the 1080 px frame.
_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 '’-!?&%$#.,"
OSWALD = dict(zip(_CHARS, map(int, """551 588 563 586 447 434 582 610 301 349 567 443 704 561 586 571 586 600 514 445
    588 526 697 515 493 433 550 385 514 514 524 509 538 439 521 538 256 170 204 324 257 483 570 1006 485 534 244 238
    """.split())))
CINZEL = dict(zip(_CHARS, map(int, """717 674 780 828 632 596 836 862 387 385 757 617 953 865 879 656 883 747 578 667
    821 728 971 729 702 661 653 393 617 563 619 554 630 545 603 630 250 200 245 380 269 462 807 740 558 575 222 231
    """.split())))


def em(text, widths, track):
    """text's width in ems, in widths' font with track em of letter-spacing after each character."""
    return sum(widths.get(c, 1000) / 1000 + track for c in text)


def key(w):
    return re.sub(r"[^a-z0-9]", "", w.lower())


def kind(words, i, name):
    """'name' (the story's), 'num', 'proper' or ''; what bonds neighbours and picks the lit word."""
    k = key(words[i]["word"])
    if k in name:
        return "name"
    if k in NUMS or k.isdigit():
        return "num"
    first = i == 0 or re.search(r"[.!?]$", words[i - 1]["word"])
    return "proper" if words[i]["word"][:1].isupper() and not first and k not in STOP else ""


def bonded(words, i, name):
    """Words i and i+1 belong together on one line: 'Point Pleasant', 'one hundred', 'seven foot'."""
    a, b = kind(words, i, name), kind(words, i + 1, name)
    return bool(a) and (a == b or (a == "num" and key(words[i + 1]["word"]) in UNITS))


def phrases(words):
    """Index runs split at punctuation and at pauses of PAUSE s or more; a one-word run ("First,") joins the next."""
    out, run = [], []
    for i, w in enumerate(words):
        run.append(i)
        nxt = words[i + 1] if i + 1 < len(words) else None
        if not nxt or re.search(r"[.,!?:;]$", w["word"]) or nxt["start"] - w["end"] >= PAUSE:
            out.append(run)
            run = []
    for k in range(len(out) - 2, -1, -1):
        if len(out[k]) == 1 and not re.search(r"[.!?]$", words[out[k][0]]["word"]):
            out[k:k + 2] = [out[k] + out[k + 1]]
    return out


def cut_cost(words, i, name):
    """What a chunk boundary after word i costs: never inside a bond; dear after a little word; cheap after a comma
    or before a little word ("...man | with wings")."""
    if i + 1 >= len(words):
        return 0
    if bonded(words, i, name):
        return math.inf
    here, nxt = key(words[i]["word"]), key(words[i + 1]["word"])
    return (4 if here in STOP else 0) - (2 if re.search(r"[,;:]$", words[i]["word"]) else 0) \
        + (1.5 if here not in STOP and nxt not in STOP else 0)


def chunks(words, name):
    """2-4 words a chunk, cut where it reads best: never inside a bond, rarely after a little word."""
    out = []
    for run in phrases(words):
        n, best = len(run), {0: (0, [])}  # DP over cut points: cost, chunk sizes
        for end in range(1, n + 1):
            for size in range(1 if n == 1 else 2, 5):
                start = end - size
                if start not in best:
                    continue
                cost = best[start][0] + abs(size - 3) / 2 + (cut_cost(words, run[end - 1], name) if end < n else 0)
                if end not in best or cost < best[end][0]:
                    best[end] = (cost, best[start][1] + [size])
        if best.get(n, (math.inf,))[0] == math.inf:  # a run DP can't split (e.g. 5 bonded words): plain fours
            best[n] = (0, [4] * (n // 4) + ([n % 4] if n % 4 else []))
        i = 0
        for size in best[n][1]:
            out.append(run[i:i + size])
            i += size
    return out


def lit(words, chunk, name):
    """The chunk's key word as a run of indices: the story's name, a creature, a number or a name, else the longest
    word that isn't a little one."""
    def score(i):
        k = key(words[i]["word"])
        return {"name": 6, "num": 4, "proper": 4}.get(kind(words, i, name), 0) + 5 * (k in CREATURES) \
            + len(k) / 30 - 9 * (k in STOP)
    best = max(chunk, key=score)
    span = [best]
    while span[-1] + 1 in chunk and bonded(words, span[-1], name):
        span.append(span[-1] + 1)
    while span[0] - 1 in chunk and bonded(words, span[0] - 1, name):
        span.insert(0, span[0] - 1)
    return set(span)


def caption_html(words, groups, name, cuts, total, band, fs, cid, cls="cap"):
    """band(t): the caption row's y for a chunk starting at t s."""
    out = []
    for g, (chunk, nxt) in enumerate(zip(groups, groups[1:] + [None])):
        start, last = words[chunk[0]]["start"], words[chunk[-1]]["end"]
        end = min(last + LINGER, words[nxt[0]]["start"]) if nxt else total  # the last line holds to the end
        later = [c for c in cuts if c > start]
        if later:  # off before the dip to black, never into the next picture
            end = min(end, max(last, later[0] - FADE))
        hot = lit(words, chunk, name)
        shown = [words[i]["word"].upper().rstrip(".,;:") for i in chunk]
        size = min(fs, int(CAP_W / max(em(w, OSWALD, 0.015) for w in shown)))  # the longest word fits the line
        spans = " ".join(f'<span class="w{" k" if i in hot else ""}" data-t="{words[i]["start"]:.3f}">'
                         f'{html.escape(w)}</span>' for i, w in zip(chunk, shown))
        out.append(f'<div id="{cid}{g}" class="clip {cls}" data-start="{start:.3f}" data-duration="{end - start:.3f}" '
                   f'data-track-index="3"><div class="row" style="top:{band(start)}px"><div class="line" '
                   f'data-out="{end:.3f}" style="font-size:{size}px">{spans}</div></div></div>')
    return "\n    ".join(out)


def page(job: Path, words: list[dict], cuts: list[float], top=()) -> str:
    """The page for one story Short: words (render's timed_words), cuts (its scene changes, s), top[k] (scene k's
    captions in the upper band); the title is the story's name (topic.txt), else scenes.json's title. The base
    video runs as long as the narration, where join_clips cut it."""
    title = p.story_name(job) or p.post_title(job).split(":", 1)[0].strip() or "Lantern Tales"
    name = {key(w) for w in title.split()}
    total = p.wav_seconds(job / "narration.wav")

    def band(t):  # a scene whose key spot is drawn low has its captions at the top
        k = sum(c <= t for c in cuts)
        return TOP_Y if k < len(top) and top[k] else CAP_Y
    # the end card: from the last spoken "Subscribe" (from its scene's cut when that is under a second before)
    ask = max((i for i, w in enumerate(words) if key(w["word"]).startswith("subscrib")), default=None)
    if ask is not None:
        at = words[ask]["start"]
        card = max((c for c in cuts if at - 1 <= c <= at), default=at - 0.3)
        story, tail = words[:ask], words[ask + 1:]
        story_cuts = [c for c in cuts if c < card]
    else:
        card, story, tail, story_cuts = None, words, [], cuts
    caps = caption_html(story, chunks(story, name), name, story_cuts + ([card] if card is not None else []), total,
                        band, CAP_FS, "c")
    end_caps = caption_html(tail, chunks(tail, name), name, [], total, lambda t: END_CAP_Y, END_CAP_FS, "e",
                            "cap endcap") if tail else ""
    fx = "\n    ".join(f'<div id="fx{k}" class="clip fx" data-start="{max(0, c - 0.3):.3f}" data-duration="0.75" '
                       f'data-track-index="4" data-cut="{c:.3f}"><div class="flare"></div><div class="burn"></div></div>'
                       for k, c in enumerate(cuts))
    parts = title.upper().split()  # a long name goes on two lines, split where they come out most even
    lines = [title.upper()] if len(title) <= 10 or len(parts) < 2 else min(
        ([" ".join(parts[:k]), " ".join(parts[k:])] for k in range(1, len(parts))),
        key=lambda ls: max(em(l, CINZEL, 0.14) for l in ls))
    letters = "<br>".join("".join(f'<span class="ch">{html.escape(ch)}</span>' for ch in line) for line in lines)
    hook_fs = min(HOOK_FS, int(HOOK_W / max(em(l, CINZEL, 0.14) for l in lines)))  # .14em tracking
    end = (f'''<div id="end" class="clip" data-start="{card:.3f}" data-duration="{total - card:.3f}" data-track-index="5"
         data-press="{words[ask]["start"] + 0.22:.3f}">
      <div id="end-shade"></div><div id="end-glow"></div>
      <div id="brand"><svg id="lantern" viewBox="0 0 40 62" width="46" height="71" aria-hidden="true">
        <path d="M14 8a6 6 0 0 1 12 0" fill="none" stroke="#e8b46a" stroke-width="2.6"/>
        <path d="M9 12h22l-3 6H12z" fill="#e8b46a"/>
        <rect x="11" y="18" width="18" height="29" rx="3" fill="rgba(255,186,90,.16)" stroke="#e8b46a" stroke-width="2.2"/>
        <ellipse id="flame" cx="20" cy="34" rx="4.2" ry="7.5" fill="#ffd27a"/>
        <path d="M10 47h20l-2 5H12z" fill="#e8b46a"/></svg><span>LANTERN TALES</span></div>
      <div id="cta"><div id="btn"><span>SUBSCRIBE</span></div>
        <div id="bellbox"><svg id="bell" viewBox="0 0 48 48" width="68" height="68" aria-hidden="true">
          <path d="M24 6c-7 0-12 5.2-12 12.4v8.4L8 32.5V35h32v-2.5l-4-5.7v-8.4C36 11.2 31 6 24 6z" fill="#ffc46b"/>
          <path d="M19.5 38a4.5 4.5 0 0 0 9 0z" fill="#ffc46b"/></svg></div></div>
    </div>''' if card is not None else "")
    return TEMPLATE.format(total=f"{total:.4f}", hook_y=HOOK_LOW if top[:1] == [True] else HOOK_Y, hook_fs=hook_fs, letters=letters, caps=caps,
                           end_caps=end_caps, fx=fx, end=end, cap_w=CAP_W, scrim_y=CAP_Y)


TEMPLATE = """<!doctype html>
<html lang="en" data-resolution="portrait">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=1080, height=1920" />
  <script src="assets/gsap.min.js"></script>
  <style>
    @font-face {{ font-family: "Oswald"; src: url("assets/fonts/oswald.woff2") format("woff2"); font-weight: 200 700; }}
    @font-face {{ font-family: "Cinzel"; src: url("assets/fonts/cinzel-700.woff2") format("woff2"); font-weight: 700; }}
    :root {{ --amber: #ffb547; --ember: #ff8a1f; --candle: #ffe3b3; --ink: #f6efe4; --night: #07090c; }}
    * {{ margin: 0; padding: 0; box-sizing: border-box; }}
    html, body {{ width: 1080px; height: 1920px; overflow: hidden; background: var(--night); }}
    #root {{ position: relative; width: 1080px; height: 1920px; overflow: hidden; }}
    #base {{ position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; object-fit: cover; z-index: 1; }}
    #vignette {{ position: absolute; inset: 0; z-index: 2; pointer-events: none;
      background: radial-gradient(ellipse 85% 70% at 50% 42%, transparent 55%, rgba(4,5,8,.55) 100%),
                  radial-gradient(ellipse 62% 9% at 50% {scrim_y}px, rgba(3,4,6,.5), rgba(3,4,6,0)); }}

    /* hook: the story's name catching like a lantern wick */
    #hook {{ position: absolute; inset: 0; z-index: 6; pointer-events: none; }}
    #hook-row {{ top: {hook_y}px; }}
    #hook-in {{ text-align: center; }}
    #hook-title {{ font: 700 {hook_fs}px/1 "Cinzel", serif; letter-spacing: .14em; margin-right: -.14em;
      color: var(--candle); white-space: nowrap;
      text-shadow: 0 0 18px rgba(255,170,70,.75), 0 0 54px rgba(255,128,24,.45), 0 6px 26px rgba(0,0,0,.85); }}
    #hook-title .ch {{ display: inline-block; }}
    #hook-rule {{ width: 520px; height: 3px; margin: 26px auto 0; border-radius: 2px;
      background: linear-gradient(90deg, transparent, var(--amber) 30%, #fff1d2 50%, var(--amber) 70%, transparent);
      box-shadow: 0 0 18px rgba(255,170,70,.8); }}

    /* captions */
    .cap {{ position: absolute; inset: 0; z-index: 5; pointer-events: none; }}
    .row, #hook-row {{ position: absolute; left: 0; right: 0; height: 0; display: flex; align-items: center;
      justify-content: center; overflow: visible; }}
    .cap .line {{ position: relative; max-width: {cap_w}px; text-align: center; text-wrap: balance;
      font-family: "Oswald", sans-serif; font-weight: 700; line-height: 1.04; letter-spacing: .015em; color: var(--ink);
      text-shadow: 0 2px 3px rgba(0,0,0,.9), 0 5px 24px rgba(0,0,0,.85); }}
    .endcap {{ z-index: 8; }}
    .cap .w {{ display: inline-block; transform-origin: 50% 70%; }}
    .cap .k {{ color: var(--amber);
      text-shadow: 0 0 14px rgba(255,160,50,.7), 0 0 38px rgba(255,120,20,.4), 0 3px 4px rgba(0,0,0,.9); }}

    /* transitions: a lantern flare and a film-burn sweep, timed to each cut */
    .fx {{ position: absolute; inset: 0; z-index: 4; pointer-events: none; }}
    .fx .flare {{ position: absolute; inset: 0; mix-blend-mode: screen; opacity: 0;
      background: radial-gradient(ellipse 70% 50% at 50% 42%, rgba(255,200,130,.55), rgba(255,130,40,.2) 45%,
                  rgba(120,40,0,0) 78%); }}
    .fx .burn {{ position: absolute; top: -10%; bottom: -10%; left: 0; width: 620px; mix-blend-mode: screen; opacity: 0;
      background: linear-gradient(90deg, rgba(255,90,0,0), rgba(255,120,30,.35) 35%, rgba(255,226,180,.6) 50%,
                  rgba(255,120,30,.35) 65%, rgba(255,90,0,0)); }}

    /* end card */
    #end {{ position: absolute; inset: 0; z-index: 7; }}
    #end-shade {{ position: absolute; inset: 0; opacity: 0;
      background: linear-gradient(to bottom, rgba(5,6,9,0) 40%, rgba(5,6,9,.72) 56%, rgba(5,6,9,.72) 74%, rgba(5,6,9,0) 92%); }}
    #end-glow {{ position: absolute; left: 140px; width: 800px; top: 920px; height: 420px; opacity: 0;
      background: radial-gradient(closest-side, rgba(255,160,60,.42), rgba(255,120,20,0)); mix-blend-mode: screen; }}
    #brand {{ position: absolute; left: 0; right: 0; top: 966px; display: flex; align-items: center;
      justify-content: center; gap: 20px; font: 700 46px/1 "Cinzel", serif; letter-spacing: .3em; color: #e9c48a;
      text-shadow: 0 0 16px rgba(255,160,60,.45), 0 3px 12px rgba(0,0,0,.9); }}
    #brand span {{ margin-right: -.3em; }}
    #lantern {{ filter: drop-shadow(0 0 10px rgba(255,170,70,.7)); }}
    #flame {{ transform-origin: 20px 41px; }}
    #cta {{ position: absolute; left: 0; right: 0; top: 1092px; display: flex; justify-content: center; gap: 22px; }}
    #btn {{ height: 128px; padding: 0 66px; border-radius: 64px; display: flex; align-items: center;
      background: linear-gradient(180deg, #ffc978, #f29a2e); color: #1c1106;
      font: 700 60px/1 "Oswald", sans-serif; letter-spacing: .14em;
      box-shadow: 0 0 34px rgba(255,150,40,.45), 0 10px 30px rgba(0,0,0,.6), inset 0 2px 0 rgba(255,255,255,.45); }}
    #btn span {{ margin-right: -.14em; }}
    #bellbox {{ width: 128px; height: 128px; border-radius: 64px; display: flex; align-items: center;
      justify-content: center; background: rgba(12,10,8,.72); border: 2px solid rgba(255,190,110,.55);
      box-shadow: 0 10px 30px rgba(0,0,0,.6); }}
    #bell {{ transform-origin: 50% 12%; }}
  </style>
</head>
<body>
  <div id="root" data-composition-id="main" data-start="0" data-duration="{total}" data-width="1080" data-height="1920">
    <video id="base" class="clip" src="assets/base.mp4" data-start="0" data-duration="{total}" data-track-index="0"
           data-has-audio="true" playsinline></video>
    <div id="vignette"></div>
    <div id="hook" class="clip" data-start="0" data-duration="2.3" data-track-index="2">
      <div id="hook-row"><div id="hook-in"><div id="hook-title">{letters}</div><div id="hook-rule"></div></div></div>
    </div>
    {caps}
    {end_caps}
    {fx}
    {end}
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    const $ = (s) => document.querySelector(s), $$ = (s) => [...document.querySelectorAll(s)];

    // hook: letters catch one after another like a wick, the glow steadies, then it lifts away
    $$("#hook-title .ch").forEach((ch, i) => {{
      const t = 0.03 * i, flick = [0.25, 0.85, 0.4, 1][i % 4];
      tl.fromTo(ch, {{ opacity: 0.6, filter: "blur(3px)" }},
        {{ keyframes: [{{ opacity: flick, filter: "blur(2px)", duration: 0.06 }}, {{ opacity: 0.3, duration: 0.05 }},
                      {{ opacity: 1, filter: "blur(0px)", duration: 0.12, ease: "power2.out" }}] }}, t);
    }});
    tl.fromTo("#hook-in", {{ scale: 1.07 }}, {{ scale: 1, duration: 0.7, ease: "expo.out" }}, 0);
    tl.fromTo("#hook-rule", {{ scaleX: 0, opacity: 0 }}, {{ scaleX: 1, opacity: 1, duration: 0.6, ease: "power3.out" }}, 0.28);
    tl.to("#hook-in", {{ y: -26, opacity: 0, filter: "blur(8px)", duration: 0.3, ease: "power2.in" }}, 1.9);

    // captions: each word pops in on its spoken time; the key word flares hot, then settles to amber
    $$(".cap .w").forEach((w) => {{
      const t = +w.dataset.t, hot = w.classList.contains("k");
      tl.fromTo(w, {{ opacity: 0, y: 16, scale: hot ? 0.7 : 0.82 }},
        {{ opacity: 1, y: 0, scale: 1, duration: hot ? 0.3 : 0.2, ease: hot ? "back.out(2.4)" : "back.out(1.8)" }}, t);
      if (hot) tl.fromTo(w, {{ color: "#fff4dc" }}, {{ color: "#ffb547", duration: 0.45, ease: "power2.out" }}, t);
    }});
    $$(".cap .line").forEach((l) => tl.to(l, {{ opacity: 0, duration: 0.12, ease: "power2.in" }}, +l.dataset.out - 0.12));

    // transitions: the flare flickers up to the cut and dies away; a burn band sweeps across
    $$(".fx").forEach((fx) => {{
      const c = +fx.dataset.cut;
      tl.fromTo(fx.querySelector(".flare"), {{ opacity: 0 }}, {{ keyframes: [
        {{ opacity: 0.5, duration: 0.14 }}, {{ opacity: 0.2, duration: 0.05 }}, {{ opacity: 0.8, duration: 0.07 }},
        {{ opacity: 0.35, duration: 0.08 }}, {{ opacity: 0, duration: 0.34, ease: "power2.out" }}] }}, c - 0.26);
      tl.fromTo(fx.querySelector(".burn"), {{ x: -1000, opacity: 0.0 }},
        {{ keyframes: [{{ x: 230, opacity: 0.6, duration: 0.3, ease: "power1.in" }},
                      {{ x: 1100, opacity: 0, duration: 0.32, ease: "power1.out" }}] }}, c - 0.3);
    }});

    // end card: night rises, the lantern lights, the button is pressed and the bell rings
    const end = $("#end");
    if (end) {{
      const s = +end.dataset.start, p = +end.dataset.press;
      tl.fromTo("#end-shade", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.45, ease: "power2.out" }}, s);
      tl.fromTo("#brand", {{ opacity: 0, y: 14 }}, {{ opacity: 1, y: 0, duration: 0.5, ease: "expo.out" }}, s + 0.05);
      tl.fromTo("#flame", {{ scaleY: 0.4, opacity: 0.3 }}, {{ keyframes: [{{ scaleY: 1.1, opacity: 1, duration: 0.12 }},
        {{ scaleY: 0.8, duration: 0.1 }}, {{ scaleY: 1.05, duration: 0.14 }}, {{ scaleY: 1, duration: 0.2 }}] }}, s + 0.1);
      tl.fromTo("#cta", {{ opacity: 0, y: 36 }}, {{ opacity: 1, y: 0, duration: 0.45, ease: "expo.out" }}, s + 0.08);
      tl.to("#btn", {{ keyframes: [{{ scale: 0.93, duration: 0.08, ease: "power2.in" }},
                                  {{ scale: 1, duration: 0.4, ease: "back.out(2.2)" }}] }}, p);
      tl.fromTo("#end-glow", {{ opacity: 0 }}, {{ keyframes: [{{ opacity: 1, duration: 0.12 }},
                                  {{ opacity: 0.55, duration: 0.6, ease: "power2.out" }}] }}, p + 0.04);
      tl.to("#bellbox", {{ borderColor: "rgba(255,200,120,1)", boxShadow: "0 0 28px rgba(255,160,50,.6), 0 10px 30px rgba(0,0,0,.6)",
                          duration: 0.2 }}, p + 0.32);
      tl.fromTo("#bell", {{ rotation: 0 }}, {{ keyframes: [{{ rotation: 20, duration: 0.09 }}, {{ rotation: -17, duration: 0.12 }},
        {{ rotation: 12, duration: 0.12 }}, {{ rotation: -7, duration: 0.12 }}, {{ rotation: 3, duration: 0.12 }},
        {{ rotation: 0, duration: 0.14 }}] }}, p + 0.32);
    }}
    window.__timelines = window.__timelines || {{}};
    window.__timelines["main"] = tl;
  </script>
</body>
</html>
"""
