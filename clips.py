"""Clip mode: cut a clipping campaign's long video into vertical clips with burned-in captions.

Only for footage a campaign gave you to clip. Steps read and write one job folder:
source.<ext> → transcript.json (Whisper, CPU) → moments.json (Gemini) → clips/<start_ms>-<end_ms>.mp4 (ffmpeg).
"""
import json
import os
import re
import shutil
import threading
from pathlib import Path

import pipeline as p

INBOX = p.ROOT / "inbox"
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
WHISPER_MODEL = "small"
END_PAD = 0.3  # seconds kept after the moment's end, so the last word isn't clipped
LAYOUTS = {
    "fit": ("split[a][b];[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=20:2[bg];"
            "[b]scale=1080:1920:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2"),
    "fill": "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
}
ASS_HEAD = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, \
StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial Black,96,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,7,3,2,70,70,480,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
MOMENTS_PROMPT = """You pick the best moments of a long video to post as vertical short clips (YouTube Shorts, TikTok, Reels).
Below is its transcript; each line starts with [start-end] in seconds.
Pick up to 5 moments, best first. Strong moments have, roughly in this order: a hook in the first sentence, an
emotional peak, a bold opinion, a surprising reveal, conflict, a quotable line, a complete short story, practical value.
- Each is 20 to 60 seconds long and makes sense on its own, without the rest of the video.
- It starts at the start of a sentence with a strong hook and ends right after the payoff. Never cut mid-sentence.
- Moments do not overlap. Use the transcript's timestamps for start and end.
- Follow the campaign rules below.
For each, write in the video's language: a hook, a title under 60 characters that starts with the main subject
people would search for and makes them watch, with no clickbait the clip doesn't pay off; a caption for the post
(one or two sentences whose first words name that subject, no hashtags); 3 to 5 hashtags without the # sign
that viewers search for; and a "score", a whole number from 0 to 100: your honest estimate of how well the clip would
do as a Short. Be strict: most moments score 40 to 75.
Return only JSON shaped like:
{{"clips": [{{"start": 12.3, "end": 48.9, "score": 70, "hook": "...", "caption": "...", "hashtags": ["..."]}}]}}

Campaign rules:
{rules}

Transcript:
{transcript}"""


def inbox_files() -> list[str]:
    """Videos in the inbox. Empty files are skipped: browsers create them as placeholders while downloading."""
    INBOX.mkdir(exist_ok=True)
    return sorted((f.name for f in INBOX.iterdir()
                   if f.is_file() and f.suffix.lower() in VIDEO_EXT and f.stat().st_size > 0), key=str.lower)


def new_clip_job(name: str, layout: str, rules: str, extra: str) -> Path:
    """name must be a video listed in the inbox; it moves into the job folder as source.<ext>."""
    if name not in inbox_files() or layout not in LAYOUTS:
        raise ValueError(f"not an inbox video and layout: {name!r}, {layout!r}")
    src = INBOX / name
    job = p.new_job(src.stem, status=None)  # no status during a slow cross-drive move, so nothing resumes it early
    try:
        shutil.move(src, job / f"source{src.suffix.lower()}")
    except BaseException:  # e.g. still downloading, so locked: leave no half-made job behind; src is untouched
        shutil.rmtree(job, ignore_errors=True)
        raise
    for file, text in (("layout.txt", layout), ("rules.txt", rules.strip()), ("extra.txt", extra.strip())):
        (job / file).write_text(text, encoding="utf-8")
    p.set_status(job, "clipping")
    return job


def is_clip(job: Path) -> bool:
    return (job / "layout.txt").exists()


def source(job: Path) -> Path | None:
    """The clip job's video; None for a story job."""
    return next(job.glob("source.*"), None)


def _source(job: Path) -> Path:
    src = source(job)
    if src is None:
        raise FileNotFoundError("The source video is missing from the job folder")
    return src


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip() if path.exists() else ""


def mmss(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


_whisper = None  # loaded once: slow to build
_whisper_lock = threading.Lock()


def whisper():
    """The CPU Whisper model, shared with story captions (pipeline.heard_words)."""
    global _whisper
    with _whisper_lock:
        if _whisper is None:
            from faster_whisper import WhisperModel
            _whisper = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
    return _whisper


def transcribe(job: Path, on_step=None, cancelled=None) -> None:
    """Word-timed transcript of the source → transcript.json. cancelled() is checked after every segment."""
    src = _source(job)
    # ponytail: decodes the whole audio into RAM (~230 MB per hour); split the source if multi-hour videos are common
    segments, info = whisper().transcribe(str(src), word_timestamps=True, vad_filter=True)
    out, shown = [], 0
    for s in segments:
        if cancelled and cancelled():
            raise p.Cancelled("cancelled")
        out.append({"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip(),
                    "words": [{"start": round(x.start, 2), "end": round(x.end, 2), "word": x.word.strip()}
                              for x in s.words or []]})
        pct = min(100, int(100 * s.end / info.duration)) if info.duration else 100
        if on_step and pct >= shown + 10:
            shown = pct
            on_step(f"Transcribed {pct}% ({mmss(s.end)} of {mmss(info.duration)})")
    (job / "transcript.json").write_text(json.dumps(
        {"duration": info.duration, "language": info.language, "segments": out}, ensure_ascii=False), encoding="utf-8")


def transcript(job: Path) -> dict:
    return json.loads((job / "transcript.json").read_text(encoding="utf-8"))


def moments(job: Path) -> list[dict]:
    return json.loads((job / "moments.json").read_text(encoding="utf-8"))["clips"]


def _save(job: Path, items: list[dict]) -> None:
    (job / "moments.json").write_text(json.dumps({"clips": items}, ensure_ascii=False, indent=1), encoding="utf-8")


def _score(value) -> int | None:
    """Gemini's 0-100 virality guess, clamped; None when it gave none or nonsense."""
    return round(min(max(value, 0), 100)) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def parse_moments(raw: str, duration: float) -> list[dict]:
    """Usable moments from Gemini's reply: the 5 best that fit (highest score first, then as listed), in video order.
    ValueError if none."""
    data = json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw))
    items = data.get("clips") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ValueError('expected {"clips": [...]}')
    scores = [_score(c.get("score")) if isinstance(c, dict) else None for c in items]
    ranked = sorted(range(len(items)), key=lambda i: -1 if scores[i] is None else scores[i], reverse=True)
    kept = []
    for c, viral in ((items[i], scores[i]) for i in ranked):
        try:
            start, end = max(0.0, float(c["start"])), min(float(duration), float(c["end"]))
            hook, tags, caption = str(c["hook"]).strip(), c.get("hashtags"), c.get("caption")
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if not hook or not 15 <= end - start <= 90 or any(start < k["end"] and k["start"] < end for k in kept):
            continue
        kept.append({"start": start, "end": end, "hook": hook, "viral": viral,
                     "caption": caption.strip() if isinstance(caption, str) else "",
                     "hashtags": [str(t) for t in tags] if isinstance(tags, list) else []})
        if len(kept) == 5:
            break
    if not kept:
        raise ValueError("Gemini returned no usable moments")
    return sorted(kept, key=lambda c: c["start"])


def pick_moments(job: Path) -> list[dict]:
    """Gemini picks the moments → moments.json. Retries once on a bad reply."""
    t = transcript(job)
    if not t["segments"]:
        raise ValueError("No speech found in the video")
    prompt = MOMENTS_PROMPT.format(
        rules=_read(job / "rules.txt") or "(none)",
        transcript="\n".join(f"[{s['start']:.1f}-{s['end']:.1f}] {s['text']}" for s in t["segments"]))
    for attempt in (1, 2):
        try:
            kept = parse_moments(p.gemini(prompt, json_mode=True), t["duration"])
            break
        except ValueError:
            if attempt == 2:
                raise
    _save(job, [{**c, "dropped": False} for c in kept])
    return moments(job)


def clip_words(t: dict, start: float, end: float) -> list[dict]:
    """Words spoken inside [start, end], timed from the clip's start."""
    return [{"start": round(max(0.0, x["start"] - start), 2), "end": round(x["end"] - start, 2), "word": x["word"]}
            for s in t["segments"] for x in s.get("words", [])
            if x["start"] >= start - 0.05 and x["end"] <= end + 0.05 and x["word"].strip()]


def chunk_words(words: list[dict], size: int = 3, gap: float = 0.6) -> list[list[dict]]:
    """Caption lines of up to `size` words, broken at sentence ends and pauses."""
    chunks = []
    for w in words:
        if (not chunks or len(chunks[-1]) == size or chunks[-1][-1]["word"][-1:] in ".!?"
                or w["start"] - chunks[-1][-1]["end"] > gap):
            chunks.append([])
        chunks[-1].append(w)
    return chunks


def ass_time(t: float) -> str:
    cs = round(t * 100)
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def ass(chunks: list[list[dict]]) -> str:
    events = []
    for i, c in enumerate(chunks):
        start, end = c[0]["start"], c[-1]["end"]
        if i + 1 < len(chunks) and chunks[i + 1][0]["start"] - end < 0.3:
            end = chunks[i + 1][0]["start"]  # bridge short gaps so lines don't flicker; overlapping lines would stack
        text = re.sub(r"[{}\\\r\n]", "", " ".join(x["word"] for x in c)).upper()  # no ASS override tags
        if end > start and text.strip():
            events.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Default,,0,0,0,,{text}\n")
    return ASS_HEAD + "".join(events)


def clip_path(job: Path, clip: dict) -> Path:
    """Named by its times, so a new pick never mistakes an old clip for its own."""
    return job / "clips" / f"{round(clip['start'] * 1000)}-{round(clip['end'] * 1000)}.mp4"


def cut(job: Path, clip: dict, t: dict, layout: str, cancelled=None) -> None:
    src, out = _source(job), clip_path(job, clip)
    out.parent.mkdir(exist_ok=True)
    end = min(clip["end"] + END_PAD, t["duration"])
    subs = out.with_suffix(".ass")
    subs.write_text(ass(chunk_words(clip_words(t, clip["start"], end))), encoding="utf-8")
    part = out.with_suffix(".part.mp4")  # a killed ffmpeg must not leave a file that looks finished
    proc = p.run_cmd(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{clip['start']:.3f}", "-i", str(src),
                      "-t", f"{end - clip['start']:.3f}", "-map", "0:v:0", "-map", "0:a:0?",
                      "-vf", f"{LAYOUTS[layout]},subtitles={subs.name}",  # relative: no Windows drive colon to escape
                      "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                      "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", part.name],
                     cancelled, cwd=out.parent, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {proc.stderr.strip()[-500:]}")
    os.replace(part, out)


def cut_clips(job: Path, on_step=None, cancelled=None) -> None:
    """Cut every moment that has no clip yet."""
    items, t = moments(job), transcript(job)
    layout = _read(job / "layout.txt") or "fit"
    for n, c in enumerate(items, 1):
        if clip_path(job, c).exists():
            continue
        if on_step:
            on_step(f"Cutting clip {n}/{len(items)}…")
        cut(job, c, t, layout, cancelled)


def caption(job: Path, n: int) -> str:
    """Post caption; the hook is the title. Moments picked before captions existed use the hook."""
    c = moments(job)[n - 1]
    return "\n\n".join(x for x in (c.get("caption") or c["hook"], p.hashtags(c["hashtags"]), _read(job / "extra.txt"))
                       if x)


def toggle_drop(job: Path, n: int) -> None:
    items = moments(job)
    items[n - 1]["dropped"] = not items[n - 1].get("dropped")
    _save(job, items)


def reset(job: Path) -> None:
    """Forget the pick so Gemini picks again; the transcript is kept."""
    (job / "moments.json").unlink(missing_ok=True)
    shutil.rmtree(job / "clips", ignore_errors=True)  # a clip open in the browser may stay; its name won't clash
