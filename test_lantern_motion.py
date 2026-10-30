import re, tempfile, wave
from pathlib import Path

import lantern_motion as lm


def _words(text, step=0.3):
    return [{"word": w, "start": round(i * step, 3), "end": round(i * step + 0.25, 3)} for i, w in enumerate(text.split())]


def test_chunks_and_key_words():
    # 2-4 words a line, never splitting "seven foot", "one hundred" or "Point Pleasant"; one key word lit, never a
    # little one; the story's name wins.
    words = _words("Two couples fled a seven foot creature chasing their car at one hundred miles per hour in Point "
                   "Pleasant. First, witnesses saw the Mothman.")
    groups = lm.chunks(words, {"mothman"})
    lines = [" ".join(words[i]["word"] for i in g) for g in groups]
    assert sum(map(len, groups)) == len(words) and all(2 <= len(g) <= 4 for g in groups), lines
    for pair in ("seven foot", "one hundred", "Point Pleasant."):
        assert any(pair in line for line in lines), (pair, lines)
    for g in groups:
        hot = lm.lit(words, g, {"mothman"})
        assert hot and not {lm.key(words[i]["word"]) for i in hot} & lm.STOP, g
    assert {lm.key(words[i]["word"]) for i in lm.lit(words, groups[-1], {"mothman"})} == {"mothman"}


def test_page():
    job = Path(tempfile.mkdtemp())
    (job / "topic.txt").write_text("Mothman: a winged figure", encoding="utf-8")
    with wave.open(str(job / "narration.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\0\0" * 8000 * 5)
    words = _words("Witnesses saw glowing eyes. A huge creature followed. Experts blamed owls. Subscribe for more "
                   "legends.", 0.32)
    cuts, top = [1.25, 2.53, 3.49], [False, True, False, False]  # scene 2's key spot drawn low: its captions up top
    page = lm.page(job, words, cuts, top)
    ask = words[11]  # "Subscribe": the end card's
    for w in words[:11] + words[12:]:  # every other word pops in on its own time
        assert f'data-t="{w["start"]:.3f}"' in page, w
    lines = re.findall(r'<div id="([ce])\d+".*?top:(\d+)px.*?</div></div></div>', page)
    rows = re.findall(r'<div id="[ce]\d+".*?</div></div></div>', page)
    assert lines and all(r.count('class="w k"') == 1 for r in rows), rows  # one lit word a line
    assert [t for c, t in lines if c == "c"] == ["1180", "500", "1180"], lines
    assert {t for c, t in lines if c == "e"} == {"1345"}  # "for more legends" under the end card
    assert ask["word"] == "Subscribe" and '<div id="end" class="clip" data-start="3.490"' in page  # from its cut
    assert f'data-press="{ask["start"] + 0.22:.3f}"' in page and ">SUBSCRIBE<" not in page.split('id="end"')[0]
    assert "MOTHMAN" in re.sub(r"<[^>]+>", "", page) and not re.search(r"https?:", page)  # only assets/
    # the name sits in the hook image's dark top third, clear of the first caption; low only when scene 1's
    # captions went up top
    assert "#hook-row { top: 330px; }" in page
    assert "#hook-row { top: 925px; }" in lm.page(job, words, cuts, [True, False, False, False])


def test_long_words_fit():
    # Sized from the fonts' measured widths: a long word, or a long name, never spills off the 1080 px frame.
    job = Path(tempfile.mkdtemp())
    (job / "topic.txt").write_text("Mammoth Mummification Wonderworkers: x", encoding="utf-8")
    with wave.open(str(job / "narration.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\0\0" * 8000 * 3)
    page = lm.page(job, _words("Incomprehensibilities WWWWWWWWWWWWWW."), [], [])
    sizes = re.findall(r'font-size:(\d+)px">(.*?)</div>', page)
    assert sizes and all(int(size) < lm.CAP_FS for size, _ in sizes), sizes
    for size, spans in sizes:
        for word in re.findall(r">([^<]+)</span>", spans):
            assert int(size) * lm.em(word, lm.OSWALD, 0.015) <= lm.CAP_W, (size, word)
    hook = int(re.search(r"#hook-title \{ font: 700 (\d+)px", page)[1])
    title = re.sub(r"<[^>]+>", "", re.search(r'<div id="hook-title">(.*?)</div>', page)[1].replace("<br>", "\n"))
    assert len(title.split("\n")) == 2 and all(hook * lm.em(l, lm.CINZEL, 0.14) <= lm.HOOK_W for l in title.split("\n"))
    assert abs(lm.em("WW", lm.OSWALD, 0) - 1.394) < 1e-9 and lm.em("—", lm.OSWALD, 0) == 1  # unknown: a whole em


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
