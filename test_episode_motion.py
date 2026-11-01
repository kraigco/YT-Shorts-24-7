import re
import tempfile
from pathlib import Path

import episode_motion as em
import skit_motion as sm
from test_skit_video import CAST, wav


def fixture(who=("You",) * 7, narrated=True):
    """A 2-chapter episode: cold open, chapter 1 (DAY 9), chapter 2 (DAY 10), closing; times known, total 40 s."""
    says = ["Something is scratching at the cabin door.", "Do not open it.",
            "The calls stopped at midnight, and nobody came back to the ridge that night.", "You lift the lantern.",
            "Red eyes, high in the pines.", "It is watching you.", "Subscribe, and watch the next episode!"]
    chapter = [0, 0, 1, 1, 2, 2, 3]
    times = [(0.0, 3.0), (3.15, 5.0), (5.15, 12.0), (12.15, 14.0), (14.15, 20.0), (20.15, 23.0), (23.15, 40.0)]
    lines = [{"who": w, "say": s, "face": "scared", "chapter": c, "narrated": narrated}
             for w, s, c in zip(who, says, chapter)]
    ep = {"chapters": [{"day": "DAY 9", "title": "The Calls Stop"}, {"day": "DAY 10", "title": "Red Eyes"}],
          "lines": lines}
    return ep, times


def clips(html, cls):
    """(id, start, end) of every clip with class cls."""
    return [(i, float(a), float(a) + float(d)) for i, a, d in re.findall(
        rf'id="([\w-]+)" class="clip {cls}[^"]*" data-start="([\d.]+)" data-duration="([\d.]+)"', html)]


def test_page():
    ep, times = fixture()
    skit_ep, _ = fixture(("Jake", "Ben", "Mia", "Jake", "Ben", "Mia", "Jake"), narrated=False)
    lantern = em.page(ep, times, "shorts", "Survive the Mothman", 3, 8)
    skit = em.page(skit_ep, times, "skit", "Prank War", 3, 8, cast=CAST)
    for html in (lantern, skit):
        # the title card at chapter 1's start, a 1.6 s DAY card at chapter 2's
        cards = clips(html, "card")
        assert [(i, a) for i, a, _ in cards] == [("day1", 5.15), ("day2", 14.15)], cards
        assert abs(cards[1][2] - cards[1][1] - em.DAY_S) < 0.002
        # subtitles cover every line's span, 2-7 words a card, in the bottom band
        subs = clips(html, "sub")
        for a, b in times:
            assert any(s <= a + 0.002 for _, s, _ in subs), (a, b)
            edge = a
            for _, s, e in sorted(subs, key=lambda c: c[1]):
                if s <= edge + 0.002 and e > edge:
                    edge = e
            assert edge >= b - 0.002, (a, b, edge)
        for body in re.split(r'class="clip sub', html)[1:]:
            words = len(re.findall(r'class="w[ "]', body.split("</div></div></div>")[0]))
            assert 2 <= words <= 7, body[:300]
        top, height = map(int, re.search(r"\.sub-row \{[^}]*top: (\d+)px; height: (\d+)px", html).groups())
        assert 950 <= top and top + height <= 1040, (top, height)
        # the end screen holds the last 15 s, after the next episode's ask
        assert f'id="end" class="clip" data-start="{40 - 15:.3f}" data-duration="15.000"' in html
        assert "Next: Ep. 4" in html and "Season finale" not in html
        # cards are full-frame interstitials, never on a face: a near-opaque backdrop, the text centred on the frame
        shade = re.search(r"\.card-shade \{ background: rgba\(\d+,\d+,\d+,([\d.]+)\); \}", html)
        assert shade and float(shade[1]) >= 0.9, shade
        assert re.search(r"\.card-in \{ position: absolute; inset: 0;", html)
        # the end screen darkens the whole frame, its column in the left third: the rest is the Studio tiles'
        dim = re.search(r"#end-shade \{ background: rgba\(\d+,\d+,\d+,([\d.]+)\); \}", html)
        assert dim and float(dim[1]) >= 0.6, dim
        left, width, scale = re.search(
            r"#end-col \{[^}]*left: (\d+)px; width: (\d+)px;[^}]*transform: scale\(([\d.]+)\)", html).groups()
        assert int(left) + int(width) * float(scale) <= 1920 / 3, (left, width, scale)
        assert not re.search(r"https?://", html)
        assert 'data-width="1920" data-height="1080"' in html
        # karaoke: a card's words all show from its start (never an empty or half-empty pill); the one being said is
        # lit from its time until the next word's, the last until the card ends
        say = re.search(r"function say\(w, t, u\) \{(.*?)\n    \}", html, re.S)
        assert say and "color" in say[1] and "y: -5" in say[1], html[-6000:]  # lit and lifted
        assert "opacity" not in say[1] and "scale" not in say[1]  # never hidden; never grown into its neighbours
        assert "function pop" not in html and "pop(w" not in html
        assert "ws.forEach((w, i) => say(w, +w.dataset.t, i + 1 < ws.length ? +ws[i + 1].dataset.t : end))" in html
        assert not re.search(r"\.(?:w|line|pill)[^{]*\{[^}]*opacity: 0", html.split("</style>")[0])  # none hidden
    assert 'aria-label="SURVIVE THE MOTHMAN · EP. 3 · DAY 9"' in lantern
    assert 'aria-label="PRANK WAR · EP. 3 · DAY 9"' in skit
    assert 'aria-label="DAY 10 · Red Eyes"' in lantern
    assert 'class="w k"' in lantern and "Cinzel" in lantern and "Oswald" in lantern  # amber key words
    hexa = lambda who: "#%02X%02X%02X" % tuple(round(c * 255) for c in CAST[who][0].color)
    pills = re.findall(r'class="clip sub[^"]*"[^>]*>.*?--c:(#\w{6})', skit)
    assert pills[:3] == [hexa("Jake"), hexa("Ben"), hexa("Mia")] and "Nunito" in skit, pills
    finale = em.page(ep, times, "shorts", "Survive the Mothman", 8, 8)
    assert "Season finale" in finale and "Next: Ep." not in finale


def test_word_times():
    ep, times = fixture()
    html = em.page(ep, times, "shorts", "Survive the Mothman", 3, 8)
    t = [float(x) for x in re.findall(r'data-t="([\d.]+)"', html)]
    assert t == sorted(t) and t[0] == 0.0 and all(0 <= x < 40 for x in t), t
    d = Path(tempfile.mkdtemp())  # a voice that starts 0.5 s into its wav: its words come in after that
    wavs = [wav(d / f"{n}.wav", (0.5, 0.0), (b - a - 0.5, 0.4)) for n, (a, b) in enumerate(times)]
    voiced = em.page(ep, times, "shorts", "Survive the Mothman", 3, 8, wavs=wavs)
    t = [float(x) for x in re.findall(r'data-t="([\d.]+)"', voiced)]
    assert abs(t[0] - (0.5 - sm.LEAD)) < 0.02, t[:3]


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
