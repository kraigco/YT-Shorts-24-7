import json, subprocess, tempfile
from pathlib import Path
from types import SimpleNamespace

import clips, pipeline
from pipeline import Cancelled, get_status, new_job, set_status


def moment(start, end, hook="Hook", tags=("a",)):
    return {"start": start, "end": end, "hook": hook, "hashtags": list(tags)}


def w(start, end, word):
    return {"start": start, "end": end, "word": word}


def test_parse_moments():
    raw = json.dumps({"clips": [moment(100, 130), moment(10, 40),
                                moment(35, 70),  # overlaps a better (earlier listed) one
                                moment(200, 205), moment(300, 500),  # too short, too long
                                moment(-5, 25),  # clamped to 0-25, still overlaps 10-40
                                moment(570, 640),  # clamped to the end of the video
                                {"start": "x", "end": 1, "hook": "h"}, "junk", moment(400, 430, hook=" "),
                                {"start": 450, "end": 480, "hook": " No tags ", "hashtags": "notalist"}]})
    got = clips.parse_moments("```json\n" + raw + "\n```", duration=600)
    assert [(c["start"], c["end"]) for c in got] == [(10, 40), (100, 130), (450, 480), (570, 600)]
    assert got[2]["hook"] == "No tags" and got[2]["hashtags"] == [] and got[0]["hashtags"] == ["a"]
    assert got[0]["caption"] == ""
    one = json.dumps({"clips": [{**moment(0, 30), "caption": " He ran. The guard clapped. "}]})
    assert clips.parse_moments(one, 60)[0]["caption"] == "He ran. The guard clapped."
    six = json.dumps({"clips": [moment(i * 100, i * 100 + 30) for i in range(6)]})
    assert [c["start"] for c in clips.parse_moments(six, 1000)] == [0, 100, 200, 300, 400]  # best 5 kept
    assert got[0]["viral"] is None  # no score given
    scored = json.dumps({"clips": [{**moment(0, 30), "score": 40}, {**moment(20, 50), "score": 104.6},  # overlap
                                   {**moment(100, 130), "score": "high"}] +
                                  [{**moment(200 + i * 40, 230 + i * 40), "score": 50 + i} for i in range(5)]})
    got = clips.parse_moments(scored, 1000)
    # the highest scores win overlaps and the 5 places; shown in video order
    assert [(c["start"], c["viral"]) for c in got] == [(20, 100), (240, 51), (280, 52), (320, 53), (360, 54)]
    for bad in ["not json", "[]", '{"clips": "x"}', '{"clips": []}', json.dumps({"clips": [moment(0, 5)]})]:
        try:
            clips.parse_moments(bad, 600)
            assert False, bad
        except ValueError:
            pass


def test_pick_moments_prompt_and_retry():
    job = Path(tempfile.mkdtemp())
    (job / "rules.txt").write_text("Only funny bits", encoding="utf-8")
    (job / "transcript.json").write_text(json.dumps({"duration": 60, "segments": [
        {"start": 0, "end": 12.5, "text": "Hello there", "words": []},
        {"start": 12.5, "end": 40, "text": "General Kenobi", "words": []}]}), encoding="utf-8")
    prompts, replies = [], iter(["not json", json.dumps({"clips": [moment(0, 30)]})])
    orig = clips.p.gemini
    clips.p.gemini = lambda prompt, json_mode=False: (prompts.append(prompt), next(replies))[1]
    try:
        got = clips.pick_moments(job)
    finally:
        clips.p.gemini = orig
    assert len(prompts) == 2 and "Only funny bits" in prompts[0] and "[0.0-12.5] Hello there" in prompts[0]
    assert got == clips.moments(job) and got[0]["dropped"] is False and got[0]["end"] == 30


class FakeWhisper:
    def transcribe(self, path, **kw):
        self.path, self.kw = path, kw
        seg = lambda s, e, text, words: SimpleNamespace(start=s, end=e, text=text, words=[
            SimpleNamespace(start=a, end=b, word=t) for a, b, t in words])
        return iter([seg(0.0, 5.0, " Hi there", [(0.5, 1.0, " Hi"), (1.1, 1.5, " there")]),
                     seg(6.0, 10.0, " Bye", [(6.0, 7.0, " Bye")])]), SimpleNamespace(duration=10.0, language="en")


def test_transcribe():
    job = Path(tempfile.mkdtemp())
    (job / "source.mkv").write_bytes(b"v")
    orig, clips._whisper = clips._whisper, FakeWhisper()
    steps = []
    try:
        clips.transcribe(job, on_step=steps.append)
        model = clips._whisper
        try:
            clips.transcribe(job, cancelled=lambda: True)
            assert False, "not cancelled"
        except Cancelled:
            pass
    finally:
        clips._whisper = orig
    assert model.path == str(job / "source.mkv") and model.kw["word_timestamps"] and model.kw["vad_filter"]
    data = json.loads((job / "transcript.json").read_text(encoding="utf-8"))
    assert data["duration"] == 10.0 and data["segments"][0] == {
        "start": 0.0, "end": 5.0, "text": "Hi there", "words": [w(0.5, 1.0, "Hi"), w(1.1, 1.5, "there")]}
    assert steps == ["Transcribed 50% (0:05 of 0:10)", "Transcribed 100% (0:10 of 0:10)"]


def test_chunk_words():
    words = [w(0.0, 0.3, "So"), w(0.3, 0.6, "he"), w(0.6, 0.9, "said"), w(0.9, 1.2, "no."),
             w(1.3, 1.5, "Then"), w(2.5, 2.8, "silence")]
    assert [[x["word"] for x in c] for c in clips.chunk_words(words)] == [["So", "he", "said"], ["no."], ["Then"],
                                                                          ["silence"]]
    assert clips.chunk_words([]) == []


def test_clip_words():
    t = {"segments": [{"words": [w(9.0, 9.9, "before")]},
                      {"words": [w(10.0, 10.4, "in"), w(19.8, 20.2, "edge"), w(20.5, 21.0, "after")]}]}
    assert [(x["start"], x["end"], x["word"]) for x in clips.clip_words(t, 10.0, 20.3)] == [
        (0.0, 0.4, "in"), (9.8, 10.2, "edge")]


def test_ass():
    text = clips.ass([[w(0.0, 0.5, "hi{\\b1}")], [w(0.6, 1.0, "you")], [w(3725.0, 3725.5, "late")]])
    events = [l for l in text.splitlines() if l.startswith("Dialogue:")]
    assert events == ["Dialogue: 0,0:00:00.00,0:00:00.60,Default,,0,0,0,,HIB1",  # no gap flicker, no ASS tags
                      "Dialogue: 0,0:00:00.60,0:00:01.00,Default,,0,0,0,,YOU",
                      "Dialogue: 0,1:02:05.00,1:02:05.50,Default,,0,0,0,,LATE"]
    assert "PlayResX: 1080" in text and "PlayResY: 1920" in text and "Arial Black" in text


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    return data["streams"][0]["width"], data["streams"][0]["height"], float(data["format"]["duration"])


def test_cut_clips():
    for layout in ("fill", "fit"):
        job = Path(tempfile.mkdtemp())
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:d=6", "-f", "lavfi",
                        "-i", "sine=d=6", "-shortest", str(job / "source.mp4")], check=True)
        (job / "layout.txt").write_text(layout)
        (job / "transcript.json").write_text(json.dumps({"duration": 6.0, "segments": [
            {"start": 1, "end": 3, "text": "hello there", "words": [w(1.2, 1.6, "hello"), w(1.7, 2.2, "there")]}]}))
        (job / "moments.json").write_text(json.dumps({"clips": [{**moment(1.0, 3.0), "dropped": False},
                                                                {**moment(3.5, 5.9), "dropped": False}]}))
        steps = []
        clips.cut_clips(job, on_step=steps.append)
        outs = [clips.clip_path(job, c) for c in clips.moments(job)]
        assert outs[0].name == "1000-3000.mp4" and steps == ["Cutting clip 1/2…", "Cutting clip 2/2…"]
        for out, want in zip(outs, (2.3, 2.5)):  # end padded 0.3 s, but never past the 6 s source
            width, height, seconds = probe(out)
            assert (width, height) == (1080, 1920) and abs(seconds - want) < 0.15, (layout, out, seconds)
        assert "HELLO" in outs[0].with_suffix(".ass").read_text(encoding="utf-8")
        assert not list(job.glob("clips/*.part.mp4"))
        mtime = outs[0].stat().st_mtime_ns
        clips.cut_clips(job, on_step=steps.append)  # finished clips are kept
        assert outs[0].stat().st_mtime_ns == mtime and len(steps) == 2


def test_inbox_and_new_clip_job():
    d = Path(tempfile.mkdtemp())
    orig = (clips.INBOX, pipeline.JOBS, clips.shutil.move)
    clips.INBOX, pipeline.JOBS = d / "inbox", d / "jobs"
    try:
        assert clips.inbox_files() == [] and clips.INBOX.is_dir()  # created on first look
        for name in ("B talk.MP4", "a.mkv", "notes.txt", "c.mov"):
            (clips.INBOX / name).write_bytes(b"v")
        (clips.INBOX / "folder.mp4").mkdir()
        (clips.INBOX / "downloading.mp4").write_bytes(b"")  # Firefox's empty placeholder while downloading
        assert clips.inbox_files() == ["a.mkv", "B talk.MP4", "c.mov"]
        for bad in [("../a.mkv", "fit"), ("notes.txt", "fit"), ("a.mkv", "zoom"), ("missing.mp4", "fit")]:
            try:
                clips.new_clip_job(*bad, "", "")
                assert False, bad
            except ValueError:
                pass
        real_move, seen = clips.shutil.move, []
        def move(src, dst):  # a slow copy across drives: resume_all must not see a job yet
            seen.append((Path(dst).parent / "status").exists())
            return real_move(src, dst)
        clips.shutil.move = move
        job = clips.new_clip_job("B talk.MP4", "fill", " be funny ", " #ad @me ")
        clips.shutil.move = real_move
        assert seen == [False] and clips.is_clip(job)
        assert get_status(job) == "clipping" and (job / "topic.txt").read_text(encoding="utf-8") == "B talk"
        assert clips.source(job) == job / "source.mp4" and not (clips.INBOX / "B talk.MP4").exists()
        assert [(job / f).read_text(encoding="utf-8") for f in ("layout.txt", "rules.txt", "extra.txt")] == [
            "fill", "be funny", "#ad @me"]
        assert clips.source(new_job("story")) is None and not clips.is_clip(new_job("story 2"))
        (job / "source.mp4").unlink()  # deleted by hand: still a clip job, with a clear error
        assert clips.is_clip(job)
        for step in (clips.transcribe, lambda j: clips.cut(j, moment(0, 20), {"duration": 30, "segments": []}, "fit")):
            try:
                step(job)
                assert False, "ran without a source"
            except FileNotFoundError as e:
                assert "source video is missing" in str(e)
        def locked(*a):
            raise PermissionError("file in use")
        clips.shutil.move = locked
        try:
            clips.new_clip_job("a.mkv", "fit", "", "")
            assert False, "move failed silently"
        except PermissionError:
            pass
        assert len(list(pipeline.JOBS.iterdir())) == 3 and (clips.INBOX / "a.mkv").exists()  # no half-made job
    finally:
        clips.INBOX, pipeline.JOBS, clips.shutil.move = orig


def test_caption_drop_and_reset():
    job = Path(tempfile.mkdtemp())
    (job / "moments.json").write_text(json.dumps({"clips": [
        {**moment(1, 20, "Big hook", ["fun", "#wow"]), "dropped": False}, {**moment(30, 50, "Plain", []), "dropped": False}]}))
    assert clips.caption(job, 2) == "Plain"
    (job / "extra.txt").write_text("#ad @me", encoding="utf-8")
    assert clips.caption(job, 1) == "Big hook\n\n#fun #wow\n\n#ad @me"  # no caption line: the hook stands in
    items = clips.moments(job)
    items[0]["caption"] = "Wrong gate, right flight."
    clips._save(job, items)
    assert clips.caption(job, 1) == "Wrong gate, right flight.\n\n#fun #wow\n\n#ad @me"
    clips.toggle_drop(job, 1)
    assert clips.moments(job)[0]["dropped"] is True and clips.moments(job)[1]["dropped"] is False
    clips.toggle_drop(job, 1)
    assert clips.moments(job)[0]["dropped"] is False
    (job / "clips").mkdir()
    (job / "clips" / "1000-20000.mp4").write_bytes(b"v")
    clips.reset(job)
    assert not (job / "moments.json").exists() and not (job / "clips").exists()


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
