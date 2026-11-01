"""A long-form episode's motion graphics: a 1920x1080 HyperFrames page that motion.py records over the episode's
caption-free picture (episode_video.py). The title card on chapter 1 ("SURVIVE THE MOTHMAN · EP. 3 · DAY 9") and a DAY
card at every other chapter, each a full-frame interstitial on a near-opaque backdrop; karaoke subtitles in the band
under the stickmen's feet (a card's words all shown, the one being said lit up); and for the last 15 s an end screen
over the whole frame darkened: the channel, SUBSCRIBE pressed, the bell and "Next: Ep. 4" (or "Season finale") in the
left third, the rest kept clear for the video tiles placed in Studio. Lantern Tales looks like its Shorts
(lantern_motion.py: Cinzel, Oswald, amber), Roommate Wars like its skits (skit_motion.py: Nunito pills in the
speaker's colour). It loads nothing but assets/."""
import html
import re
import string
from pathlib import Path

import lantern_motion as lm
import skit_motion as sm
import skit_video as sv

END, TITLE_S, DAY_S = 15.0, 3.0, 1.6  # s: the end screen (YouTube's end-screen window), the title card, a DAY card
SUB_TOP, SUB_H, SUB_W = 950, 90, 1600  # the subtitle band, px: under the two-shot's feet (skit_video's 900)
MOST, BEST, CHARS = 7, 5, 42  # words a subtitle card holds at most, and reads best at; letters past CHARS cost
BIG_W = 1500  # px a card's big line fits in
# Nunito 900's advance by letter class in thousandths of an em (fontkit): lower 550, upper 700, digits 600, space 286.
# ponytail: class averages, a long run of m's or w's runs ~20% wide; a per-glyph table (as lantern's) if one spills.
NUNITO = {**dict.fromkeys(string.ascii_lowercase, 560), **dict.fromkeys(string.ascii_uppercase, 700),
          **dict.fromkeys(string.digits, 600), " ": 286}


def chunks(words: list[str]) -> list[list[int]]:
    """A line's words as subtitle cards of 2-7 (a one-word line: 1), cut where it reads best: after a sentence, then
    a clause, rarely after a little word ("at | midnight"), across a sentence's end ("there? I told") or into a card
    too long to read at a glance."""
    def cut(w):
        return 0 if re.search(r"[.!?…][\"'”’)]*$", w) else 0.5 if re.search(r"[,;:—–]$", w) else \
            3 if lm.key(w) in lm.STOP else 1.5
    n, best = len(words), {0: (0.0, [])}
    for end in range(1, n + 1):
        for size in range(1 if n == 1 else 2, MOST + 1):
            start = end - size
            if start in best:
                long = max(0, len(" ".join(words[start:end])) - CHARS)
                across = sum(cut(w) == 0 for w in words[start:end - 1])
                cost = best[start][0] + abs(size - BEST) * 0.4 + long * 0.2 + across \
                    + (cut(words[end - 1]) if end < n else 0)
                if end not in best or cost < best[end][0]:
                    best[end] = (cost, best[start][1] + [list(range(start, end))])
    return best[n][1]


def word_times(words: list[str], a: float, b: float, wav: Path | None) -> list[float]:
    """Each word's start: the line's span (its voiced part, given its wav) shared out by syllables, as skit_motion."""
    if wav is None:
        return sm.word_starts(words, a, b)
    lo, hi = sm.voiced(wav)
    return [max(a, a + t - sm.LEAD) for t in sm.word_starts(words, lo, hi)]


def subtitles(ep: dict, times: list, lantern: bool, name: set, cast: dict | None, wavs) -> str:
    """Every line's subtitle cards, back to back over its span: the first from the line's start, each next from its
    first word, the last held into the gap before the next line (no flicker between lines) and faded out there."""
    out, total = [], times[-1][1]
    for n, (ln, (a, b)) in enumerate(zip(ep["lines"], times)):
        words = sv.printable(ln["say"] if lantern else sv.capitalized(ln["say"], cast or {})).split()
        t = word_times(words, a, b, wavs[n] if wavs else None)
        cards = chunks(words)
        hold = min(b + lm.LINGER, times[n + 1][0] if n + 1 < len(times) else total)  # into the gap, not the next line
        member = (cast or {}).get(ln["who"])
        color = "#%02X%02X%02X" % tuple(round(c * 255) for c in member[0].color) if member else sm.SUN
        for j, card in enumerate(cards):
            start = a if j == 0 else t[card[0]]
            end = t[cards[j + 1][0]] if j + 1 < len(cards) else hold
            fade = f' data-out="{end:.3f}"' if j + 1 == len(cards) else ""
            if lantern:
                hot = lm.lit([{"word": w} for w in words], card, name)
                shown = [words[i].upper().rstrip(".,;:") for i in card]
                size = min(62, int(SUB_W / max(1.0, lm.em(" ".join(shown), lm.OSWALD, 0.015))))  # "..." shows as ""
                inner = (f'<div class="line"{fade} style="font-size:{size}px">' + " ".join(
                    f'<span class="w{" k" if i in hot else ""}" data-t="{t[i]:.3f}">{html.escape(w)}</span>'
                    for i, w in zip(card, shown)) + "</div>")
            else:
                text = " ".join(words[i] for i in card)
                size = min(50, int((SUB_W - 90) / (lm.em(text, NUNITO, 0) + 0.1 * len(card))))  # .w margins
                inner = (f'<div class="pill"{fade} style="--c:{color}"><p class="line" style="font-size:{size}px">'
                         + " ".join(f'<span class="w" data-t="{t[i]:.3f}">{html.escape(words[i])}</span>'
                                    for i in card) + "</p></div>")
            out.append(f'<div id="s{n}-{j}" class="clip sub{" first" if j == 0 else ""}" data-start="{start:.3f}" '
                       f'data-duration="{end - start:.3f}" data-track-index="3"><div class="sub-row">{inner}</div>'
                       f'</div>')
    return "\n    ".join(out)


def chapter_cards(ep: dict, times: list, lantern: bool, season_title: str, n: int) -> str:
    """The title card at chapter 1's first line, a DAY card at every other chapter's."""
    out = []
    for c, ch in enumerate(ep["chapters"], 1):
        at = next(times[i][0] for i, ln in enumerate(ep["lines"]) if ln["chapter"] == c)
        title = c == 1
        big = season_title.upper() if title else ch["day"]
        label = f"{season_title.upper()} · EP. {n} · {ch['day']}" if title else f"{ch['day']} · {ch['title']}"
        wide = lm.em(big, lm.CINZEL, 0.12) if lantern else lm.em(big, NUNITO, 0.02)
        fs = min(110 if title else 150, int(BIG_W / wide))
        letters = "".join(f'<span class="ch">{html.escape(x)}</span>' for x in big)
        burst = "" if lantern or title else (
            f'<svg class="burst" viewBox="-430 -230 860 460" preserveAspectRatio="none">'
            f'<polygon points="{sm.starburst(14, 400, 205, 0.7)}" transform="translate(0 16)" fill="{sm.INK}"/>'
            f'<polygon points="{sm.starburst(14, 400, 205, 0.7)}" fill="{sm.SUN}" stroke="{sm.INK}" stroke-width="10" '
            f'stroke-linejoin="round"/></svg>')
        meta = f'<div class="meta">EP. {n} · {html.escape(ch["day"])}</div>' if title else ""
        rule = '<div class="rule"></div>' if lantern else ""
        out.append(f'<div id="day{c}" class="clip card{" title" if title else ""}" data-start="{at:.3f}" '
                   f'data-duration="{TITLE_S if title else DAY_S:.3f}" data-track-index="4" '
                   f'aria-label="{html.escape(label)}"><div class="card-shade"></div><div class="card-in">'
                   f'<div class="big-wrap">{burst}<div class="big" style="font-size:{fs}px">{letters}</div></div>'
                   f'{meta}{rule}<div class="chap">{html.escape(ch["title"])}</div></div></div>')
    return "\n    ".join(out)


def page(ep: dict, times: list[tuple[float, float]], kind: str, season_title: str, n: int, planned: int, *,
         cast: dict | None = None, wavs: list[Path] | None = None) -> str:
    """Episode n of planned's page: ep as episode.parse_episode gives it, times[i] line i's (start, end) s, kind
    "shorts" (Lantern Tales) or "skit" (Roommate Wars). cast (skit.load_cast's) colours a skit's subtitles by speaker;
    wavs, the lines' voices, time the words from where each voice starts (else from the line's start)."""
    lantern, total = kind == "shorts", times[-1][1]
    name = {lm.key(w) for w in season_title.split()} - lm.STOP  # the season's name words light up amber
    end = max(0.0, total - END)
    finale = n >= planned
    style = LANTERN if lantern else SKIT
    out = SKELETON.replace("%%CSS%%", style["css"]).replace("%%JS%%", style["js"])
    for key, value in {"END": style["end"], "SUBS": subtitles(ep, times, lantern, name, cast, wavs),
                       "CARDS": chapter_cards(ep, times, lantern, season_title, n),
                       "NEXT": "Season finale" if finale else f"Next: Ep. {n + 1}",
                       "ARROW": "" if finale else style["arrow"], "SPARKS": SPARKS, "TOTAL": f"{total:.3f}",
                       "END_AT": f"{end:.3f}", "END_FOR": f"{total - end:.3f}", "SUB_TOP": str(SUB_TOP),
                       "SUB_H": str(SUB_H), "INK": sm.INK, "SUN": sm.SUN, "OUTLINE": sm.outline(4, 5),
                       "OUTLINE_BIG": sm.outline(8, 13)}.items():
        out = out.replace(f"%%{key}%%", value)
    return out


SPARKS = "".join(f'<svg class="spark" id="sp{i}" viewBox="-14 -14 28 28"><path d="M0-13 3.5-3.5 13 0 3.5 3.5 0 13'
                 f'-3.5 3.5-13 0-3.5-3.5Z"/></svg>' for i in range(8))  # skit_motion's, for the press

SKELETON = """<!doctype html>
<html lang="en" data-resolution="landscape">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=1920, height=1080" />
  <script src="assets/gsap.min.js"></script>
  <style>
    @font-face { font-family: "Oswald"; src: url("assets/fonts/oswald.woff2") format("woff2"); font-weight: 200 700; }
    @font-face { font-family: "Cinzel"; src: url("assets/fonts/cinzel-700.woff2") format("woff2"); font-weight: 700; }
    @font-face { font-family: "Nunito"; src: url("assets/fonts/nunito-900.woff2") format("woff2"); font-weight: 900; }
    :root { --amber: #ffb547; --candle: #ffe3b3; --ink: #f6efe4; --night: #07090c; --sun: %%SUN%%; --dark: %%INK%%; }
    * { margin: 0; padding: 0; box-sizing: border-box; }
    html, body { width: 1920px; height: 1080px; overflow: hidden; background: #000; }
    #root { position: relative; width: 1920px; height: 1080px; overflow: hidden; }
    #base { position: absolute; left: 0; top: 0; width: 1920px; height: 1080px; object-fit: cover; z-index: 1; }

    /* subtitles: one card at a time in the band under the feet */
    .sub { position: absolute; inset: 0; z-index: 6; pointer-events: none; }
    .sub-row { position: absolute; left: 0; right: 0; top: %%SUB_TOP%%px; height: %%SUB_H%%px; display: flex;
      align-items: center; justify-content: center; overflow: visible; }
    .sub .w { display: inline-block; }

    /* chapter cards: full-frame interstitials, the text centred on a near-opaque backdrop, never on a face */
    .card { position: absolute; inset: 0; z-index: 4; pointer-events: none; }
    .card-shade { position: absolute; inset: 0; opacity: 0; }
    .card-in { position: absolute; inset: 0; display: flex; flex-direction: column;
      align-items: center; justify-content: center; text-align: center; }
    .big-wrap { position: relative; }
    .big { position: relative; white-space: nowrap; }
    .big .ch { display: inline-block; white-space: pre; }

    /* end screen: the whole frame darkened, the column in the left third; the right two-thirds are the tiles' */
    #end { position: absolute; inset: 0; z-index: 5; pointer-events: none; }
    #end-shade { position: absolute; inset: 0; opacity: 0; }
    #end-col { position: absolute; left: 24px; width: 840px; top: 0; height: 920px; display: flex;
      flex-direction: column; align-items: center; justify-content: center; gap: 56px;
      transform: scale(.72); transform-origin: 0 50%; }
    #next { display: flex; align-items: center; gap: 22px; text-transform: uppercase; white-space: nowrap; }
%%CSS%%
  </style>
</head>
<body>
  <div id="root" data-composition-id="main" data-start="0" data-duration="%%TOTAL%%" data-width="1920" data-height="1080">
    <video id="base" class="clip" src="assets/base.mp4" data-start="0" data-duration="%%TOTAL%%" data-track-index="0"
           muted playsinline></video>
    <div id="scrim"></div>
    %%SUBS%%
    %%CARDS%%
    <div id="end" class="clip" data-start="%%END_AT%%" data-duration="%%END_FOR%%" data-track-index="5">
      <div id="end-shade"></div>%%END%%
    </div>
  </div>
  <script>
    const tl = gsap.timeline({ paused: true });
    const $ = (s) => document.querySelector(s), $$ = (s) => [...document.querySelectorAll(s)];
    const E = $("#end"), S = +E.dataset.start, D = +E.dataset.duration, P = S + 1.4;  // the press, 1.4 s in
    const loops = (t, step) => Math.max(0, Math.floor(t / step));  // a finite repeat that fills t s
%%JS%%
    // karaoke: a card shows all its words at once; each lights up from its spoken time until the next one's
    $$(".sub").forEach((c) => {
      const ws = [...c.querySelectorAll(".w")], end = +c.dataset.start + +c.dataset.duration;
      ws.forEach((w, i) => say(w, +w.dataset.t, i + 1 < ws.length ? +ws[i + 1].dataset.t : end));
    });
    $$(".sub [data-out]").forEach((l) => tl.to(l, { opacity: 0, duration: 0.12, ease: "power2.in" }, +l.dataset.out - 0.12));
    window.__timelines = window.__timelines || {};
    window.__timelines["main"] = tl;
  </script>
</body>
</html>
"""

LANTERN = {"css": """
    #scrim { position: absolute; inset: 0; z-index: 2; pointer-events: none;
      background: radial-gradient(ellipse 46% 13% at 50% 995px, rgba(3,4,6,.55), rgba(3,4,6,0)); }
    .sub .line { font-family: "Oswald", sans-serif; font-weight: 700; line-height: 1.04; letter-spacing: .015em;
      color: var(--ink); white-space: nowrap;
      text-shadow: 0 2px 3px rgba(0,0,0,.9), 0 4px 18px rgba(0,0,0,.85); }
    .sub .w { transform-origin: 50% 70%; }
    .sub .k { color: var(--amber);
      text-shadow: 0 0 12px rgba(255,160,50,.7), 0 0 30px rgba(255,120,20,.4), 0 3px 4px rgba(0,0,0,.9); }

    .card-shade { background: rgba(4,5,8,.95); }
    .big { font-family: "Cinzel", serif; font-weight: 700; line-height: 1; letter-spacing: .12em;
      margin-right: -.12em; color: var(--candle);
      text-shadow: 0 0 18px rgba(255,170,70,.75), 0 0 54px rgba(255,128,24,.45), 0 6px 26px rgba(0,0,0,.85); }
    .meta { margin-top: 26px; font: 700 44px/1 "Oswald", sans-serif; letter-spacing: .3em; margin-right: -.3em;
      color: var(--amber); text-shadow: 0 0 14px rgba(255,160,50,.6), 0 3px 10px rgba(0,0,0,.9); }
    .rule { width: 560px; height: 3px; margin-top: 28px; border-radius: 2px;
      background: linear-gradient(90deg, transparent, var(--amber) 30%, #fff1d2 50%, var(--amber) 70%, transparent);
      box-shadow: 0 0 18px rgba(255,170,70,.8); }
    .chap { margin-top: 26px; max-width: 1400px; font: 500 46px/1.15 "Oswald", sans-serif; letter-spacing: .12em;
      text-transform: uppercase; color: var(--ink); text-shadow: 0 2px 3px rgba(0,0,0,.9), 0 4px 18px rgba(0,0,0,.85); }

    #end-shade { background: rgba(5,6,9,.72); }
    #end-glow { position: absolute; left: 26px; width: 600px; top: 330px; height: 260px; opacity: 0;
      background: radial-gradient(closest-side, rgba(255,160,60,.42), rgba(255,120,20,0)); mix-blend-mode: screen; }
    #brand { display: flex; align-items: center; gap: 20px; font: 700 50px/1 "Cinzel", serif; letter-spacing: .3em;
      color: #e9c48a; text-shadow: 0 0 16px rgba(255,160,60,.45), 0 3px 12px rgba(0,0,0,.9); }
    #brand span { margin-right: -.3em; }
    #lantern { filter: drop-shadow(0 0 10px rgba(255,170,70,.7)); }
    #flame { transform-origin: 20px 41px; }
    #cta { display: flex; gap: 22px; }
    #btn { height: 120px; padding: 0 62px; border-radius: 60px; display: flex; align-items: center;
      background: linear-gradient(180deg, #ffc978, #f29a2e); color: #1c1106;
      font: 700 58px/1 "Oswald", sans-serif; letter-spacing: .14em;
      box-shadow: 0 0 34px rgba(255,150,40,.45), 0 10px 30px rgba(0,0,0,.6), inset 0 2px 0 rgba(255,255,255,.45); }
    #btn span { margin-right: -.14em; }
    #bellbox { width: 120px; height: 120px; border-radius: 60px; display: flex; align-items: center;
      justify-content: center; background: rgba(12,10,8,.72); border: 2px solid rgba(255,190,110,.55);
      box-shadow: 0 10px 30px rgba(0,0,0,.6); }
    #bell { transform-origin: 50% 12%; }
    #next { font: 700 54px/1 "Cinzel", serif; letter-spacing: .1em; color: var(--candle);
      text-shadow: 0 0 18px rgba(255,170,70,.6), 0 4px 18px rgba(0,0,0,.9); }
    #arrow { filter: drop-shadow(0 0 8px rgba(255,170,70,.7)); }""",
           "end": """<div id="end-glow"></div>
      <div id="end-col">
        <div id="brand"><svg id="lantern" viewBox="0 0 40 62" width="46" height="71" aria-hidden="true">
          <path d="M14 8a6 6 0 0 1 12 0" fill="none" stroke="#e8b46a" stroke-width="2.6"/>
          <path d="M9 12h22l-3 6H12z" fill="#e8b46a"/>
          <rect x="11" y="18" width="18" height="29" rx="3" fill="rgba(255,186,90,.16)" stroke="#e8b46a" stroke-width="2.2"/>
          <ellipse id="flame" cx="20" cy="34" rx="4.2" ry="7.5" fill="#ffd27a"/>
          <path d="M10 47h20l-2 5H12z" fill="#e8b46a"/></svg><span>LANTERN TALES</span></div>
        <div id="cta"><div id="btn"><span>SUBSCRIBE</span></div>
          <div id="bellbox"><svg id="bell" viewBox="0 0 48 48" width="64" height="64" aria-hidden="true">
            <path d="M24 6c-7 0-12 5.2-12 12.4v8.4L8 32.5V35h32v-2.5l-4-5.7v-8.4C36 11.2 31 6 24 6z" fill="#ffc46b"/>
            <path d="M19.5 38a4.5 4.5 0 0 0 9 0z" fill="#ffc46b"/></svg></div></div>
        <div id="next"><span>%%NEXT%%</span>%%ARROW%%</div>
      </div>""",
           "arrow": '<svg id="arrow" viewBox="0 0 60 40" width="72" height="48" aria-hidden="true"><path d="M4 20h46M34 '
                    '5l16 15-16 15" fill="none" stroke="#ffb547" stroke-width="6" stroke-linecap="round" '
                    'stroke-linejoin="round"/></svg>',
           "js": """
    // subtitles: the word being said glows candle-bright and lifts, then settles back (a key word to its amber)
    function say(w, t, u) {
      const rest = w.classList.contains("k") ? "#ffb547" : "#f6efe4", lit = "#ffd27a";
      tl.fromTo(w, { color: rest, scale: 1 }, { color: lit, scale: 1.12, duration: 0.08, ease: "power2.out",
        immediateRender: false }, t);
      tl.fromTo(w, { color: lit, scale: 1.12 }, { color: rest, scale: 1, duration: 0.1, ease: "power2.in",
        immediateRender: false }, Math.max(u, t + 0.08));
    }

    // cards: the night closes in, the big line catches like a wick, the rule and the chapter rise; then they lift away
    $$(".card").forEach((c) => {
      const s = +c.dataset.start, e = s + +c.dataset.duration, q = (x) => c.querySelector(x);
      tl.fromTo(q(".card-shade"), { opacity: 0 }, { opacity: 1, duration: 0.3, ease: "power2.out" }, s);
      c.querySelectorAll(".ch").forEach((ch, i) => {
        const flick = [0.25, 0.85, 0.4, 1][i % 4];
        tl.fromTo(ch, { opacity: 0.12 }, { keyframes: [{ opacity: flick, duration: 0.06 }, { opacity: 0.3, duration: 0.05 },
          { opacity: 1, duration: 0.12, ease: "power2.out" }] }, s + 0.03 * i);
      });
      tl.fromTo(q(".card-in"), { scale: 1.06 }, { scale: 1, duration: 0.7, ease: "expo.out" }, s);
      tl.fromTo(q(".rule"), { scaleX: 0, opacity: 0 }, { scaleX: 1, opacity: 1, duration: 0.5, ease: "power3.out" }, s + 0.2);
      tl.fromTo(c.querySelectorAll(".meta, .chap"), { opacity: 0, y: 14 },
        { opacity: 1, y: 0, duration: 0.4, ease: "expo.out", stagger: 0.12 }, s + 0.25);
      tl.to(q(".card-in"), { y: -22, opacity: 0, filter: "blur(6px)", duration: 0.3, ease: "power2.in" }, e - 0.3);
      tl.to(q(".card-shade"), { opacity: 0, duration: 0.3, ease: "power2.in" }, e - 0.3);
    });

    // end screen: night rises on the left, the lantern lights, SUBSCRIBE is pressed, the bell rings, the arrow
    // nods at the tiles on the right
    tl.fromTo("#end-shade", { opacity: 0 }, { opacity: 1, duration: 0.6, ease: "power2.out" }, S);
    tl.fromTo("#brand", { opacity: 0, y: 14 }, { opacity: 1, y: 0, duration: 0.5, ease: "expo.out" }, S + 0.1);
    tl.fromTo("#flame", { scaleY: 0.4, opacity: 0.3 }, { keyframes: [{ scaleY: 1.1, opacity: 1, duration: 0.12 },
      { scaleY: 0.8, duration: 0.1 }, { scaleY: 1.05, duration: 0.14 }, { scaleY: 1, duration: 0.2 }] }, S + 0.15);
    tl.to("#flame", { scaleY: 0.86, duration: 0.17, ease: "sine.inOut", repeat: loops(D - 1, 0.17), yoyo: true }, S + 0.8);
    tl.fromTo("#cta", { opacity: 0, y: 30 }, { opacity: 1, y: 0, duration: 0.45, ease: "expo.out" }, S + 0.2);
    tl.fromTo("#next", { opacity: 0, x: -30 }, { opacity: 1, x: 0, duration: 0.5, ease: "expo.out" }, S + 0.5);
    tl.to("#btn", { keyframes: [{ scale: 0.93, duration: 0.08, ease: "power2.in" },
                                { scale: 1, duration: 0.4, ease: "back.out(2.2)" }] }, P);
    tl.fromTo("#end-glow", { opacity: 0 }, { keyframes: [{ opacity: 1, duration: 0.12 },
                                { opacity: 0.55, duration: 0.6, ease: "power2.out" }] }, P + 0.04);
    tl.to("#bellbox", { borderColor: "rgba(255,200,120,1)", boxShadow: "0 0 28px rgba(255,160,50,.6), 0 10px 30px rgba(0,0,0,.6)",
                        duration: 0.2 }, P + 0.32);
    tl.fromTo("#bell", { rotation: 0 }, { keyframes: [{ rotation: 20, duration: 0.09 }, { rotation: -17, duration: 0.12 },
      { rotation: 12, duration: 0.12 }, { rotation: -7, duration: 0.12 }, { rotation: 3, duration: 0.12 },
      { rotation: 0, duration: 0.14 }] }, P + 0.32);
    if ($("#arrow")) tl.to("#arrow", { x: 14, duration: 0.5, ease: "sine.inOut", repeat: loops(D - 2, 0.5), yoyo: true }, S + 1.5);"""}

SKIT = {"css": """
    .pill { padding: 5px 34px 9px; background: var(--c); border: 5px solid var(--dark); border-radius: 30px;
      box-shadow: 0 6px 0 var(--dark), inset 0 -8px 0 rgba(0,0,0,.16), inset 0 5px 0 rgba(255,255,255,.3); }
    .pill .line { font-family: "Nunito", sans-serif; font-weight: 900; color: #fff; line-height: 1.12;
      white-space: nowrap; text-shadow: %%OUTLINE%%; }
    .pill .w { margin: 0 .05em; }

    .card-shade { background: rgba(10,10,18,.95); }
    .card-in { font-family: "Nunito", sans-serif; font-weight: 900; }
    .burst { position: absolute; left: -170px; top: -110px; width: calc(100% + 340px); height: calc(100% + 220px);
      overflow: visible; }
    .big { color: #fff; line-height: 1.05; letter-spacing: .02em; text-shadow: %%OUTLINE_BIG%%; }
    .meta { margin-top: 30px; padding: 6px 32px 10px; background: var(--sun); color: var(--dark);
      border: 6px solid var(--dark); border-radius: 24px; font-size: 48px; box-shadow: 0 8px 0 var(--dark); }
    .chap { margin-top: 30px; max-width: 1400px; padding: 8px 36px 12px; background: #3A3A58; color: #fff;
      border-radius: 24px; font-size: 50px; line-height: 1.15; }

    #end-shade { background: rgba(27,27,47,.7); }
    #end-col { font-family: "Nunito", sans-serif; font-weight: 900; }
    #brand { color: #fff; font-size: 80px; line-height: 1; letter-spacing: .03em; text-shadow: %%OUTLINE_BIG%%; }
    #sub-btn { position: relative; width: 740px; height: 138px; }
    .sub-shadow { position: absolute; left: 0; top: 14px; width: 600px; height: 124px; border-radius: 62px; background: var(--dark); }
    #sub-face { position: absolute; left: 0; top: 0; width: 600px; height: 124px; border-radius: 62px; overflow: hidden;
      background: #E8352E; border: 7px solid var(--dark);
      box-shadow: inset 0 -12px 0 rgba(0,0,0,.18), inset 0 7px 0 rgba(255,255,255,.28); }
    #sub-on { position: absolute; inset: 0; background: #3A3A58; opacity: 0; }
    .lbl { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; gap: 14px;
      color: #fff; font-size: 56px; letter-spacing: .04em; }
    #sub-l2 { opacity: 0; }
    #sub-ring { position: absolute; left: -10px; top: -10px; width: 620px; height: 144px; border-radius: 72px;
      border: 9px solid var(--sun); opacity: 0; }
    #sub-bell { position: absolute; left: 636px; top: 10px; width: 104px; height: 104px; border-radius: 50%;
      background: var(--sun); border: 7px solid var(--dark); box-shadow: 0 12px 0 var(--dark);
      display: flex; align-items: center; justify-content: center; }
    .spark { position: absolute; left: 280px; top: 42px; width: 40px; height: 40px; overflow: visible; opacity: 0;
      fill: var(--sun); stroke: var(--dark); stroke-width: 2.5; }
    #cursor { position: absolute; left: 410px; top: 66px; overflow: visible; opacity: 0; }
    #next { padding: 10px 38px 14px; background: var(--dark); color: var(--sun); border-radius: 28px; font-size: 56px;
      box-shadow: 0 9px 0 rgba(0,0,0,.35); }""",
        "end": """
      <div id="end-col">
        <div id="brand">ROOMMATE WARS</div>
        <div id="sub-btn">
          <div class="sub-shadow"></div>
          <div id="sub-ring"></div>
          <div id="sub-face">
            <div id="sub-on"></div>
            <div class="lbl" id="sub-l1"><svg viewBox="0 0 40 40" width="44" height="44"><rect x="2" y="6" width="36" height="28" rx="9" fill="#fff"/><path d="M16 13v14l12-7z" fill="#E8352E"/></svg>SUBSCRIBE</div>
            <div class="lbl" id="sub-l2">SUBSCRIBED<svg viewBox="0 0 40 40" width="46" height="46"><path d="M8 21l8 8 17-18" fill="none" stroke="%%SUN%%" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/></svg></div>
          </div>
          <div id="sub-bell"><svg viewBox="0 0 48 48" width="62" height="62"><path d="M24 7c-7.5 0-12 5.6-12 13v8.5L7 34v3h34v-3l-5-5.5V20c0-7.4-4.5-13-12-13z" fill="%%INK%%"/><circle cx="24" cy="41" r="4.6" fill="%%INK%%"/></svg></div>
          %%SPARKS%%
          <svg id="cursor" viewBox="-4 -4 64 86" width="78" height="104"><path d="M0 0v64l17-16 11 26 12-5-11-25h23z" fill="#fff" stroke="%%INK%%" stroke-width="6" stroke-linejoin="round"/></svg>
        </div>
        <div id="next"><span>%%NEXT%%</span>%%ARROW%%</div>
      </div>""",
        "arrow": '<svg id="arrow" viewBox="0 0 60 40" width="72" height="48" aria-hidden="true"><path d="M4 20h46M34 '
                 '5l16 15-16 15" fill="none" stroke="%%SUN%%" stroke-width="8" stroke-linecap="round" '
                 'stroke-linejoin="round"/></svg>',
        "js": """
    // a decaying side-to-side shake on sel's x, n swings from t
    function shake(sel, t, amp, n = 6, step = 0.035) {
      for (let k = 1; k <= n; k++)
        tl.to(sel, { x: (k % 2 ? -1 : 1) * amp * (1 - k / (n + 1)), duration: step, ease: "none" }, t + (k - 1) * step);
      tl.to(sel, { x: 0, duration: step, ease: "none" }, t + n * step);
    }
    // subtitles: a line's pill pops in its speaker's colour with all its words; the word said turns sun-yellow
    function say(w, t, u) {
      tl.fromTo(w, { color: "#ffffff", scale: 1 }, { color: "%%SUN%%", scale: 1.15, duration: 0.08, ease: "power2.out",
        immediateRender: false }, t);
      tl.fromTo(w, { color: "%%SUN%%", scale: 1.15 }, { color: "#ffffff", scale: 1, duration: 0.1, ease: "power2.in",
        immediateRender: false }, Math.max(u, t + 0.08));
    }
    $$(".sub.first .pill").forEach((p) => tl.fromTo(p, { scale: 0.7, opacity: 0 },
      { scale: 1, opacity: 1, duration: 0.22, ease: "back.out(2.2)" }, +p.closest(".sub").dataset.start));

    // cards: the big line slams down (on a starburst, for a DAY), the badges flip in; then it all snaps away
    $$(".card").forEach((c) => {
      const s = +c.dataset.start, e = s + +c.dataset.duration, q = (x) => c.querySelector(x);
      tl.fromTo(q(".card-shade"), { opacity: 0 }, { opacity: 1, duration: 0.2, ease: "power2.out" }, s);
      tl.fromTo(q(".big-wrap"), { scale: 2.2, opacity: 0, rotation: -14 },
        { scale: 1, opacity: 1, rotation: -3, duration: 0.16, ease: "power4.in" }, s);
      tl.to(q(".big-wrap"), { scaleX: 1.1, scaleY: 0.88, duration: 0.05, ease: "power2.out" }, s + 0.16);
      tl.to(q(".big-wrap"), { scaleX: 1, scaleY: 1, duration: 0.35, ease: "elastic.out(1, 0.4)" }, s + 0.21);
      shake(q(".card-in"), s + 0.16, 12, 5);
      if (q(".burst")) tl.fromTo(q(".burst"), { rotation: -6 }, { rotation: 5, duration: e - s, ease: "none" }, s);
      tl.fromTo(c.querySelectorAll(".meta, .chap"), { scale: 0, rotation: -12 },
        { scale: 1, rotation: (i) => [-2, 1.5][i % 2], duration: 0.3, ease: "back.out(2.5)", stagger: 0.08 }, s + 0.24);
      tl.to(q(".card-in"), { scale: 0, opacity: 0, duration: 0.15, ease: "back.in(2)" }, e - 0.15);
      tl.to(q(".card-shade"), { opacity: 0, duration: 0.15, ease: "power2.in" }, e - 0.15);
    });

    // end screen: the button pops, a cursor taps it, it flips to SUBSCRIBED with sparks and a ringing bell; the
    // next-episode badge points at the tiles on the right
    tl.fromTo("#end-shade", { opacity: 0 }, { opacity: 1, duration: 0.4, ease: "power2.out" }, S);
    tl.fromTo("#brand", { scale: 0, rotation: -10 }, { scale: 1, rotation: -3, duration: 0.4, ease: "back.out(2.4)" }, S + 0.05);
    tl.fromTo("#sub-btn", { scale: 0, rotation: -12, y: 80 }, { scale: 1, rotation: -2, y: 0, duration: 0.42, ease: "back.out(2.2)" }, S + 0.15);
    tl.fromTo("#sub-bell", { scale: 0, rotation: -40 }, { scale: 1, rotation: 0, duration: 0.3, ease: "back.out(3)" }, S + 0.33);
    tl.fromTo("#next", { scale: 0, rotation: 10 }, { scale: 1, rotation: 2, duration: 0.36, ease: "back.out(2.4)" }, S + 0.5);
    tl.fromTo("#cursor", { x: 260, y: 260, opacity: 0 }, { x: 0, y: 0, opacity: 1, duration: 0.42, ease: "power3.out" }, P - 0.6);
    tl.to("#cursor", { scale: 0.82, transformOrigin: "6% 5%", duration: 0.06, ease: "power2.in" }, P - 0.06);
    tl.to("#cursor", { scale: 1, duration: 0.16, ease: "back.out(3)" }, P + 0.06);
    tl.to("#sub-face", { y: 10, scale: 0.95, duration: 0.06, ease: "power2.in" }, P - 0.06);
    tl.to("#sub-face", { y: 0, scale: 1, duration: 0.32, ease: "back.out(3)" }, P + 0.06);
    tl.fromTo("#sub-ring", { scale: 0.9, opacity: 1 }, { scale: 1.3, opacity: 0, duration: 0.45, ease: "power2.out", immediateRender: false }, P);
    tl.to("#sub-on", { opacity: 1, duration: 0.05 }, P - 0.02);
    tl.to("#sub-l1", { opacity: 0, y: -24, duration: 0.05, ease: "power2.in" }, P - 0.02);
    tl.fromTo("#sub-l2", { opacity: 0, y: 30 }, { opacity: 1, y: 0, duration: 0.2, ease: "back.out(2.5)" }, P + 0.07);
    for (let k = 0; k < 8; k++) {
      const a = (k * 45 + 22) * Math.PI / 180;
      tl.fromTo(`#sp${k}`, { x: 0, y: 0, scale: 0.2, opacity: 1, rotation: 0 },
                { x: 300 * Math.cos(a), y: 120 * Math.sin(a), scale: 1.1, rotation: 90, duration: 0.5, ease: "power3.out", immediateRender: false }, P);
      tl.to(`#sp${k}`, { opacity: 0, scale: 0.4, duration: 0.2 }, P + 0.42);
    }
    [14, -11, 8, -5, 2, 0].forEach((r, k) =>
      tl.to("#sub-bell", { rotation: r, transformOrigin: "50% 12%", duration: 0.07, ease: "sine.inOut" }, P + 0.1 + k * 0.07));
    tl.to("#cursor", { x: 220, y: 240, opacity: 0, duration: 0.3, ease: "power2.in" }, P + 0.4);
    if ($("#arrow")) tl.to("#arrow", { x: 14, duration: 0.45, ease: "sine.inOut", repeat: loops(D - 2, 0.45), yoyo: true }, S + 1.5);"""}
