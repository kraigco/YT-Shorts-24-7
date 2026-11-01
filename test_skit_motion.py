import json, re, tempfile
from pathlib import Path

import skit_motion as sm
import skit_video as sv
from test_skit_video import CAST, line, wav


def test_page():
    d = Path(tempfile.mkdtemp())
    skit = {"lines": [line("Ben", "Why is the fridge screaming?", "shocked"), line("Jake", "jake did it.", reveal=True),
                      line("Mia", "Subscribe!", "smug")]}
    wavs = [wav(d / f"{n}.wav", (0.3, 0.0), (1.0, 0.4)) for n in range(3)]
    times = sv.spans([sv.line_seconds(w) for w in wavs], freeze_after=1)
    html = sm.page(skit, CAST, wavs, times, times[1][1])
    hexa = lambda who: "#%02X%02X%02X" % tuple(round(c * 255) for c in CAST[who][0].color)
    assert re.findall(r'id="c\d" style="--c:(#\w{6})', html) == [hexa("Ben"), hexa("Jake"), hexa("Mia")]
    assert 'id="cap0" class="clip cap" data-start="0.000"' in html and 'class="card hook" id="c0"' in html  # the slam
    assert f'id="sting" class="clip cap" data-start="{times[1][1]:.3f}"' in html  # on the reveal's sting
    assert f'id="sub" class="clip cap" data-start="{times[2][0]:.3f}"' in html  # the end card on the last line
    assert ">Jake</span>" in html  # names spelled as the cast spells them
    data = json.loads(re.search(r"const D = (\{.*\});", html).group(1))
    # each line's words come in once its voice is loud (0.3 s in), LEAD early, in order
    assert all(abs(L["words"][0] - (L["a"] + 0.3 - sm.LEAD)) < 0.002 and L["words"] == sorted(L["words"])
               for L in data["lines"]), data
    assert not re.search(r"https?://", html)  # GSAP and the font from assets/: renders offline
    assert 'id="sting"' not in sm.page(skit, CAST, wavs, times, None)


def test_end_label():
    # A Short cut from an episode closes on a 2 s card pointing to the full episode, with a subscribe ask; other
    # Shorts have none.
    d = Path(tempfile.mkdtemp())
    skit = {"lines": [line("Ben", "Why is the fridge screaming?", "shocked"), line("Jake", "Not me.", "smug")]}
    wavs = [wav(d / f"{n}.wav", (2.0, 0.4)) for n in range(2)]
    times = sv.spans([sv.line_seconds(w) for w in wavs])
    total = times[-1][1]
    html = sm.page(skit, CAST, wavs, times, None, end_label="Full episode: Survive the <Mothman> Ep. 3")
    assert f'id="end" class="clip cap" data-start="{total - 2:.3f}" data-duration="2.000"' in html  # the last 2 s
    assert ">Full episode: Survive the &lt;Mothman&gt; Ep. 3<" in html and ">Subscribe for every episode<" in html
    assert json.loads(re.search(r"const D = (\{.*\});", html).group(1))["end"] == round(total - 2, 3)
    plain = sm.page(skit, CAST, wavs, times, None)
    assert 'id="end"' not in plain and json.loads(re.search(r"const D = (\{.*\});", plain).group(1))["end"] is None


def test_narrated_lines_have_no_name_tag():
    # A narrated line (a Lantern episode's) is the narrator's, not the stickman's: its card has no "YOU" tag.
    d = Path(tempfile.mkdtemp())
    skit = {"lines": [dict(line("Ben", "You hear it first.", "scared"), narrated=True), line("Jake", "Not me.")]}
    wavs = [wav(d / f"{n}.wav", (1.0, 0.4)) for n in range(2)]
    html = sm.page(skit, CAST, wavs, sv.spans([sv.line_seconds(w) for w in wavs]), None)
    cards = re.findall(r'<div id="cap\d".*?</p>', html, re.S)
    assert 'class="tag"' not in cards[0] and '<div class="tag">JAKE</div>' in cards[1]
    assert [L["tag"] for L in json.loads(re.search(r"const D = (\{.*\});", html).group(1))["lines"]] == [False, True]


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
