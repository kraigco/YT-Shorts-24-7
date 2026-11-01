"""Roommate Wars' motion graphics, a page motion.py records over the skit's caption-free picture: a comic speech card
per line in the speaker's color with his name tag, its words popping in time with the voice; line 1 slamming in with a
shake, impact lines and a punch-in; a GOTCHA starburst on the reveal's sting; a SUBSCRIBE button a cursor presses on
the last line; for a Short cut from an episode, a closing card naming the full episode. The cards sit on skit_video's
caption line, where faces and hands stay clear."""
import html
import json
import math
import re
from pathlib import Path

import numpy as np

import skit_video as sv

INK, SUN = "#1B1B2F", "#FFD23F"
LEAD = 0.1  # the estimate runs ~0.1 s behind Whisper's word starts (checked on the candy bowl skit)


def voiced(wav: Path) -> tuple[float, float]:
    """First and last 10 ms of the line louder than 10% of its peak, in seconds."""
    rate, x = sv._mono(wav)
    n = rate // 100
    rms = np.sqrt(np.mean(x[:len(x) // n * n].reshape(-1, n) ** 2, axis=1))
    on = np.flatnonzero(rms > 0.1 * rms.max()) if len(rms) and rms.max() > 0 else []
    return (on[0] / 100, (on[-1] + 1) / 100) if len(on) else (0.0, len(x) / rate)


def word_starts(words: list[str], start: float, end: float) -> list[float]:
    """Each word's start, the voiced span shared out by syllables (vowel groups), plus a beat per word gap.
    ponytail: an estimate good to about 0.15 s; forced alignment (Whisper word times) if karaoke must be exact."""
    weight = [max(1, len(re.findall(r"[aeiouy]+", w.lower()))) + 0.4 for w in words]
    total, out, acc = sum(weight), [], 0.0
    for w in weight:
        out.append(start + (end - start) * acc / total)
        acc += w
    return out


def font_px(text: str, reveal: bool) -> int:
    n = len(text)
    return round((86 if n <= 20 else 76 if n <= 34 else 66) * (1.1 if reveal else 1))


def starburst(spikes: int, rx: float, ry: float, inner: float) -> str:
    pts = []
    for k in range(spikes * 2):
        a = math.pi * k / spikes - math.pi / 2
        r = 1 if k % 2 == 0 else inner * (0.92 if k % 4 == 1 else 1.06)  # uneven troughs read hand-drawn
        pts.append(f"{rx * r * math.cos(a):.1f},{ry * r * math.sin(a):.1f}")
    return " ".join(pts)


def outline(r: float, drop: float) -> str:
    """CSS text-shadow: an r px ink outline round the letters, and a hard shadow drop px down."""
    ring = [f"{r * math.cos(k * math.pi / 8):.1f}px {r * math.sin(k * math.pi / 8):.1f}px 0 {INK}" for k in range(16)]
    return ",".join(ring + [f"0 {drop}px 0 {INK}"])


def page(skit: dict, cast: dict, wavs: list[Path], times: list[tuple[float, float]], sting_at: float | None,
         end_label: str = "") -> str:
    """The composition's index.html: times are skit_video.spans, sting_at the reveal's sting (None: no reveal);
    end_label, when set, the card over the last skit_video.END_S s (an episode Short's "Full episode: <season> Ep. N"),
    with its subscribe ask. A narrated line's card has no name tag: the narrator says it, not the stickman."""
    lines, caps = [], []
    for n, (ln, wav, (a, b)) in enumerate(zip(skit["lines"], wavs, times)):
        text = sv.printable(sv.capitalized(ln["say"], cast))
        words = text.split()
        color = "#%02X%02X%02X" % tuple(round(c * 255) for c in cast[ln["who"]][0].color)
        lines.append({"a": round(a, 3), "b": round(b, 3), "reveal": bool(ln.get("reveal")),
                      "shout": ln.get("tone") == "shout", "tilt": (-1.5, 1.2)[n % 2], "tag": not ln.get("narrated"),
                      "words": [round(max(a, a + t - LEAD), 3) for t in word_starts(words, *voiced(wav))]})
        spans = " ".join(f'<span class="w" id="c{n}w{k}">{html.escape(w)}</span>' for k, w in enumerate(words))
        rays = "".join(f'<div class="ray" style="left:{x};transform:rotate({d}deg)"><div class="bar" id="c{n}r{i}">'
                       f'</div></div>' for i, (x, d) in enumerate([("-16px", d) for d in (-148, -168, 168, 148)]
                                                                   + [("calc(100% + 16px)", d) for d in (-32, -12, 12, 32)])
                       ) if n == 0 else ""
        tag = "" if ln.get("narrated") else f'<div class="tag">{html.escape(ln["who"].upper())}</div>'
        caps.append(f'''
      <div id="cap{n}" class="clip cap" data-start="{a:.3f}" data-duration="{b - a:.3f}" data-track-index="2">
        <div class="band"><div class="card{' hook' if n == 0 else ''}" id="c{n}" style="--c:{color};--fs:{font_px(text, ln.get('reveal'))}px">{rays}
          {tag}
          <p class="words">{spans}</p>
        </div></div>
      </div>''')
    total = round(times[-1][1], 3)
    if sting_at is not None and sting_at >= total - 0.3:  # a reveal on the last line: no time left for the sting
        sting_at = None
    nxt = [x["a"] for x in lines if sting_at is not None and x["a"] > sting_at]
    after = nxt[0] if nxt else total  # the sting holds through the freeze, to the next line
    last = lines[-1]
    sting = f'''
      <div id="sting" class="clip cap" data-start="{sting_at:.3f}" data-duration="{after - sting_at:.3f}" data-track-index="3">
        <div class="band"><div id="sting-in">
          <svg id="burst" viewBox="-430 -230 860 460" width="860" height="460">
            <polygon points="{starburst(14, 400, 205, 0.7)}" transform="translate(0 16)" fill="{INK}"/>
            <polygon points="{starburst(14, 400, 205, 0.7)}" fill="{SUN}" stroke="{INK}" stroke-width="10" stroke-linejoin="round"/>
            <polygon points="{starburst(14, 300, 150, 0.78)}" fill="#FFF3B0"/>
          </svg>
          <div id="gotcha">GOTCHA!</div>
        </div></div>
      </div>''' if sting_at is not None else ""
    sparks = "".join(f'<svg class="spark" id="sp{i}" viewBox="-14 -14 28 28"><path d="M0-13 3.5-3.5 13 0 3.5 3.5 0 13'
                     f'-3.5 3.5-13 0-3.5-3.5Z"/></svg>' for i in range(8))
    sub = f'''
      <div id="sub" class="clip cap" data-start="{last['a']:.3f}" data-duration="{total - last['a']:.3f}" data-track-index="4">
        <div class="sub-band"><div id="sub-btn">
          <div class="sub-shadow"></div>
          <div id="sub-ring"></div>
          <div id="sub-face">
            <div id="sub-on"></div>
            <div class="lbl" id="sub-l1"><svg viewBox="0 0 40 40" width="44" height="44"><rect x="2" y="6" width="36" height="28" rx="9" fill="#fff"/><path d="M16 13v14l12-7z" fill="#E8352E"/></svg>SUBSCRIBE</div>
            <div class="lbl" id="sub-l2">SUBSCRIBED<svg viewBox="0 0 40 40" width="46" height="46"><path d="M8 21l8 8 17-18" fill="none" stroke="{SUN}" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/></svg></div>
          </div>
          <div id="sub-bell"><svg viewBox="0 0 48 48" width="62" height="62"><path d="M24 7c-7.5 0-12 5.6-12 13v8.5L7 34v3h34v-3l-5-5.5V20c0-7.4-4.5-13-12-13z" fill="{INK}"/><circle cx="24" cy="41" r="4.6" fill="{INK}"/></svg></div>
          {sparks}
          <svg id="cursor" viewBox="-4 -4 64 86" width="78" height="104"><path d="M0 0v64l17-16 11 26 12-5-11-25h23z" fill="#fff" stroke="{INK}" stroke-width="6" stroke-linejoin="round"/></svg>
        </div></div>
      </div>'''
    end_at = round(max(0.0, total - sv.END_S), 3) if end_label else None
    end = f'''
      <div id="end" class="clip cap" data-start="{end_at:.3f}" data-duration="{total - end_at:.3f}" data-track-index="5">
        <div class="end-band"><div id="end-card"><div>{html.escape(end_label)}</div>
          <div class="end-ask">{sv.END_ASK}</div></div></div>
      </div>''' if end_label else ""
    data = json.dumps({"lines": lines, "sting": sting_at, "after": after, "sub": last["a"], "total": total,
                       "end": end_at})
    out = TEMPLATE
    for key, value in {"TOTAL": f"{total:.3f}", "CAPS": "".join(caps), "STING": sting, "SUB": sub, "END": end,
                       "DATA": data, "INK": INK, "SUN": SUN, "OUTLINE": outline(6, 9), "OUTLINE_BIG": outline(9, 16),
                       "CAPTION_Y": str(sv.CAPTION_Y)}.items():
        out = out.replace(f"%%{key}%%", value)
    return out


# The pilot's page (approved), with GSAP and Nunito from motion.py's assets/ instead of the internet.
TEMPLATE = """<!doctype html>
<html lang="en" data-resolution="portrait">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=1080, height=1920" />
    <script src="assets/gsap.min.js"></script>
    <style>
      @font-face { font-family: "Nunito"; src: url("assets/fonts/nunito-900.woff2") format("woff2"); font-weight: 900; }
      :root { --ink: %%INK%%; --sun: %%SUN%%; }
      * { margin: 0; padding: 0; box-sizing: border-box; }
      html, body { margin: 0; width: 1080px; height: 1920px; overflow: hidden; background: #000; }
      #root { position: relative; width: 1080px; height: 1920px; overflow: hidden;
              font-family: "Nunito", sans-serif; font-weight: 900; }
      #stage { position: absolute; inset: 0; }
      #base { position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; object-fit: cover; }
      #flash { position: absolute; inset: 0; background: #fff; opacity: 0; z-index: 6; pointer-events: none; }
      .cap { position: absolute; inset: 0; z-index: 3; }

      /* speech card: centred on the old caption line, so faces (above 1040) stay clear */
      .band { position: absolute; left: 0; right: 0; top: %%CAPTION_Y%%px; height: 0;
              display: flex; align-items: center; justify-content: center; }
      .card { position: relative; max-width: 900px; padding: 18px 46px 28px; background: var(--c);
              border: 7px solid var(--ink); border-radius: 42px; text-align: center;
              box-shadow: 0 14px 0 var(--ink), inset 0 -12px 0 rgba(0,0,0,.16), inset 0 7px 0 rgba(255,255,255,.3); }
      .card.hook { max-width: 820px; }
      .words { color: #fff; font-size: var(--fs); line-height: 1.12; text-wrap: balance; overflow-wrap: anywhere;
               text-shadow: %%OUTLINE%%; }
      .w { display: inline-block; margin: 0 .05em; }
      .tag { position: absolute; left: 34px; top: -32px; padding: 3px 18px 6px; background: var(--ink); color: var(--c);
             font-size: 32px; line-height: 1.15; letter-spacing: .08em; border-radius: 14px; }
      .ray { position: absolute; top: 50%; width: 0; height: 0; }
      .bar { position: absolute; left: 0; top: -9px; width: 118px; height: 18px; border-radius: 9px; background: #fff;
             border: 4px solid var(--ink); opacity: 0; }

      /* reveal sting */
      #sting-in { position: relative; width: 860px; height: 460px; display: flex; align-items: center; justify-content: center; }
      #burst { position: absolute; left: 0; top: 0; overflow: visible; }
      #gotcha { position: relative; color: #fff; font-size: 142px; letter-spacing: .02em; text-shadow: %%OUTLINE_BIG%%; }

      /* subscribe end card */
      .sub-band { position: absolute; left: 0; right: 0; top: 1445px; height: 0;
                  display: flex; align-items: center; justify-content: center; }
      #sub-btn { position: relative; width: 740px; height: 124px; }
      .sub-shadow { position: absolute; left: 0; top: 14px; width: 600px; height: 124px; border-radius: 62px; background: var(--ink); }
      #sub-face { position: absolute; left: 0; top: 0; width: 600px; height: 124px; border-radius: 62px; overflow: hidden;
                  background: #E8352E; border: 7px solid var(--ink);
                  box-shadow: inset 0 -12px 0 rgba(0,0,0,.18), inset 0 7px 0 rgba(255,255,255,.28); }
      #sub-on { position: absolute; inset: 0; background: #3A3A58; opacity: 0; }
      .lbl { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; gap: 14px;
             color: #fff; font-size: 56px; letter-spacing: .04em; }
      #sub-l2 { opacity: 0; }
      #sub-ring { position: absolute; left: -10px; top: -10px; width: 620px; height: 144px; border-radius: 72px;
                  border: 9px solid var(--sun); opacity: 0; }
      #sub-bell { position: absolute; left: 636px; top: 10px; width: 104px; height: 104px; border-radius: 50%;
                  background: var(--sun); border: 7px solid var(--ink); box-shadow: 0 12px 0 var(--ink);
                  display: flex; align-items: center; justify-content: center; }
      .spark { position: absolute; left: 280px; top: 42px; width: 40px; height: 40px; overflow: visible; opacity: 0;
               fill: var(--sun); stroke: var(--ink); stroke-width: 2.5; }
      #cursor { position: absolute; left: 410px; top: 66px; overflow: visible; opacity: 0; }

      /* an episode Short's closing card: up top, over the faces' heads, clear of the line cards and the button */
      .end-band { position: absolute; left: 0; right: 0; top: 260px; height: 0;
                  display: flex; align-items: center; justify-content: center; }
      #end-card { max-width: 900px; padding: 18px 44px 24px; background: var(--sun); color: var(--ink);
                  border: 7px solid var(--ink); border-radius: 36px; box-shadow: 0 14px 0 var(--ink);
                  font-size: 64px; line-height: 1.1; text-align: center; text-wrap: balance; }
      .end-ask { margin-top: 10px; font-size: 46px; }
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="%%TOTAL%%" data-width="1080" data-height="1920">
      <div id="stage">
        <video id="base" class="clip" src="assets/base.mp4" data-start="0" data-track-index="0"
               muted playsinline></video>
      </div>%%CAPS%%%%STING%%%%SUB%%%%END%%
      <div id="flash"></div>
    </div>
    <script>
      const D = %%DATA%%;
      const SUN = getComputedStyle(document.documentElement).getPropertyValue("--sun").trim();
      const tl = gsap.timeline({ paused: true });

      // a decaying side-to-side shake on sel's x, n swings from t
      function shake(sel, t, amp, n = 6, step = 0.035) {
        for (let k = 1; k <= n; k++)
          tl.to(sel, { x: (k % 2 ? -1 : 1) * amp * (1 - k / (n + 1)), duration: step, ease: "none" }, t + (k - 1) * step);
        tl.to(sel, { x: 0, duration: step, ease: "none" }, t + n * step);
      }

      // HOOK: line 1 is on screen at frame 0 (the thumbnail), slams down, shakes the shot, flings impact rays
      const H = D.lines[0];
      if (H.tag) tl.set("#c0 .tag", { rotation: -4 }, 0);
      tl.fromTo("#c0", { scale: 1.24, rotation: -7 }, { scale: 0.93, rotation: -1, duration: 0.1, ease: "power3.in" }, 0);
      tl.to("#c0", { scale: 1, rotation: H.tilt, duration: 0.5, ease: "elastic.out(1.1, 0.45)" }, 0.1);
      shake("#c0", 0.1, 14);
      tl.fromTo("#stage", { scale: 1.09 }, { scale: 1, duration: 0.55, ease: "expo.out", immediateRender: false }, 0.1);
      shake("#stage", 0.1, 16);
      for (let i = 0; i < 8; i++) {
        const t = 0.1 + (i % 4) * 0.015;
        tl.fromTo(`#c0r${i}`, { x: 4, scaleX: 0.1, opacity: 1, transformOrigin: "0% 50%" },
                  { x: 22, scaleX: 1, duration: 0.12, ease: "power3.out", immediateRender: false }, t);
        tl.to(`#c0r${i}`, { x: 120, scaleX: 0, duration: 0.2, ease: "power2.in" }, t + 0.14);
      }
      H.words.forEach((t, k) => {  // karaoke: each word goes yellow with a bump as it is said
        tl.to(`#c0w${k}`, { color: SUN, scale: 1.14, duration: 0.07, ease: "power2.out" }, t);
        tl.to(`#c0w${k}`, { scale: 1, duration: 0.2, ease: "back.out(3)" }, t + 0.07);
      });

      // every other line: the card pops, its name tag flips in, words pop as they are said
      D.lines.forEach((L, i) => {
        if (i === 0) return;
        const c = `#c${i}`;
        tl.fromTo(c, { scale: 0.5, rotation: L.tilt * 5, y: 40, opacity: 0 },
                  { scale: 1, rotation: L.tilt, y: 0, opacity: 1, duration: 0.34, ease: "back.out(2.2)" }, L.a);
        if (L.tag) tl.fromTo(`${c} .tag`, { scale: 0, rotation: -30 }, { scale: 1, rotation: -4, duration: 0.3, ease: "back.out(3)" }, L.a + 0.1);
        L.words.forEach((t, k) => tl.fromTo(`#c${i}w${k}`, { opacity: 0, scale: 0.4, y: 28 },
          { opacity: 1, scale: 1, y: 0, duration: 0.24, ease: "back.out(1.8)" }, Math.max(L.a + 0.04, t)));
        if (L.shout) shake(c, L.a + 0.3, 9, 5);
      });
      D.lines.forEach((L, i) => tl.to(`#c${i}`, { scale: 0.88, opacity: 0, duration: 0.1, ease: "power2.in" }, L.b - 0.1));

      // REVEAL STING: on the sting sound at the reveal line's end, through the freeze
      if (D.sting !== null) {
        const R = D.sting;
        tl.fromTo("#flash", { opacity: 0 }, { opacity: 0.4, duration: 0.03, ease: "none", immediateRender: false }, R);
        tl.to("#flash", { opacity: 0, duration: 0.18, ease: "power2.out" }, R + 0.03);
        tl.fromTo("#burst", { scale: 0, rotation: -35, transformOrigin: "50% 50%" },
                  { scale: 1, rotation: 0, duration: 0.3, ease: "back.out(2.2)" }, R);
        tl.to("#burst", { rotation: 6, duration: Math.max(0.1, D.after - R - 0.45), ease: "none" }, R + 0.3);
        tl.fromTo("#gotcha", { scale: 2.8, opacity: 0, rotation: -18 },
                  { scale: 1, opacity: 1, rotation: -7, duration: 0.13, ease: "power4.in" }, R + 0.04);
        tl.to("#gotcha", { scaleX: 1.12, scaleY: 0.84, duration: 0.05, ease: "power2.out" }, R + 0.17);
        tl.to("#gotcha", { scaleX: 1, scaleY: 1, duration: 0.35, ease: "elastic.out(1, 0.4)" }, R + 0.22);
        tl.fromTo("#stage", { scale: 1.05 }, { scale: 1, duration: 0.45, ease: "expo.out", immediateRender: false }, R + 0.17);
        shake("#stage", R + 0.17, 14);
        tl.to("#sting-in", { scale: 0, opacity: 0, duration: 0.15, ease: "back.in(2)" }, D.after - 0.15);
      }

      // SUBSCRIBE: the button pops, a cursor taps it, it flips to SUBSCRIBED with sparks and a ringing bell
      const S = D.sub, P = Math.min(S + 1.0, Math.max(S + 0.6, D.total - 0.7));  // a short last line still gets the press
      tl.fromTo("#sub-btn", { scale: 0, rotation: -12, y: 80 }, { scale: 1, rotation: -2, y: 0, duration: 0.42, ease: "back.out(2.2)" }, S + 0.12);
      tl.fromTo("#sub-bell", { scale: 0, rotation: -40 }, { scale: 1, rotation: 0, duration: 0.3, ease: "back.out(3)" }, S + 0.3);
      tl.fromTo("#cursor", { x: 260, y: 260, opacity: 0 }, { x: 0, y: 0, opacity: 1, duration: 0.42, ease: "power3.out" }, S + 0.48);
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

      // FULL EPISODE: an episode Short's closing card pops in for its last seconds
      if (D.end !== null)
        tl.fromTo("#end-card", { scale: 0, rotation: -10 }, { scale: 1, rotation: -2, duration: 0.4, ease: "back.out(2.2)" }, D.end);

      window.__timelines = window.__timelines || {};
      window.__timelines["main"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""
