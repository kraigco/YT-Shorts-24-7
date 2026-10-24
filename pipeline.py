"""Shorts pipeline steps. Each step reads and writes one job folder: jobs/<date>-<slug>/."""
import base64
import difflib
import json
import math
import os
import random
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent
JOBS = ROOT / "jobs"
CREDIT = "Voice: Kyutai Pocket TTS (CC-BY-4.0)"
# Who every viewer-facing text is written for: tier-1 countries pay the highest ad rates.
AUDIENCE = "viewers in the United States, Canada, the UK and Australia"
STATUSES = ("drafted", "script_ok", "images_ok", "rendered", "clipping", "clips_ready", "done", "rejected")


class QuotaError(Exception):
    """A free-tier quota is used up; retry on the next daily run."""


class Cancelled(Exception):
    """The user pressed Cancel; the step stopped at a safe point."""


def run_cmd(args: list[str], cancelled=None, **kwargs) -> subprocess.CompletedProcess:
    """subprocess.run with captured output that kills the whole process tree once cancelled() is true."""
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs) as proc:
        while True:
            try:
                out, err = proc.communicate(timeout=1)  # retrying after a timeout loses no output
                return subprocess.CompletedProcess(args, proc.returncode, out, err)
            except subprocess.TimeoutExpired:
                if cancelled and cancelled():
                    if os.name == "nt":  # kill() alone would leave the launcher's children running
                        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
                    else:  # ponytail: direct child only; start_new_session + killpg if needed off Windows
                        proc.kill()
                    proc.communicate()
                    raise Cancelled("cancelled")


def load_env(path: Path = ROOT / ".env") -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].rstrip("-")
    return slug or "untitled"


def new_job(topic: str, today: date | None = None, status: str | None = "drafted") -> Path:
    """status None leaves the folder invisible to the dashboard until the caller sets one."""
    base = JOBS / f"{(today or date.today()):%Y-%m-%d}-{slugify(topic)}"
    job, n = base, 1
    while job.exists():
        n += 1
        job = base.with_name(f"{base.name}-{n}")
    job.mkdir(parents=True)
    (job / "topic.txt").write_text(topic, encoding="utf-8")
    if status:
        set_status(job, status)
    return job


def get_status(job: Path) -> str:
    return (job / "status").read_text(encoding="utf-8").strip()


def set_status(job: Path, status: str) -> None:
    if status not in STATUSES:
        raise ValueError(f"unknown status: {status}")
    (job / "status").write_text(status, encoding="utf-8")


SCRIPT_PROMPT = """Write a 130-160 word spoken story about: {topic}
It is the narration for a vertical short video for """ + AUDIENCE + """.
- American English spelling and phrasing; US units (miles, feet, pounds, degrees Fahrenheit).
- The first sentence is the hook: under 15 words, shaped as {hook}.
  Never open with a date, "Have you ever" or "Imagine".
- Name the place, person, ship or event in the first two sentences: viewers search for it by that name.
- Short spoken sentences. Each one adds a new detail; save the strangest for the end.
- Stick to documented facts; say "legend says" or "some claim" for anything unproven. The topic's hook is only
  a teaser: where it conflicts with the documented story, follow the documented story.
- Plain narration only: no headings, emojis, scene directions or speaker labels.
- No health, financial or legal advice.
- Advertiser-friendly, so it earns full ads: state deaths and injuries plainly and briefly, never in graphic detail
  (no blood, bodies, wounds or how someone suffered); no profanity, sexual content, drugs, self-harm or cruelty;
  nothing that mocks a group of people.
- The last sentence leads straight back into the first, so the Short loops when it replays.
  No "follow for more" line: a replay counts for more than the ask.
Return only the story text."""

SCENES_PROMPT = """Split this exact script into 6 to 8 consecutive scenes of similar length.
Keep the original wording; every sentence must appear in exactly one scene, in order.
For each scene write an image_prompt describing one vertical illustration of that moment, with no text or lettering in the image.
Keep every image advertiser-friendly: no blood, gore, wounds, corpses, weapons aimed at anyone, nudity or
frightening close-ups of faces; no logos, brands or famous characters; no lifelike portraits of real people
(show them small, from a distance or from behind).
Also write, all in American English for """ + AUDIENCE + """:
- a title under 60 characters that starts with the name people search for (the place, person, ship or event)
  and adds a curiosity hook the video pays off; no clickbait, all caps, emojis or hype words like amazing,
  incredible, insane or shocking;
- a caption for the post: one or two sentences whose first words repeat that name and tease the mystery,
  no hashtags;
- 3 to 5 hashtags without the # sign: one for the story's name, the rest broad ones these viewers follow
  and search (like history, mystery, unsolved).
Return only JSON shaped like:
{{"title": "...", "caption": "...", "hashtags": ["..."], "scenes": [{{"narration": "...", "image_prompt": "..."}}]}}

Script:
{script}"""


def gemini(prompt: str, json_mode: bool = False) -> str:
    """Tries GEMINI_MODEL, then GEMINI_FALLBACK_MODEL when the first is overloaded, slow or out of quota."""
    models = dict.fromkeys([os.environ.get("GEMINI_MODEL") or "gemini-flash-latest",
                            os.environ.get("GEMINI_FALLBACK_MODEL") or "gemini-flash-lite-latest"])
    body = {"contents": [{"parts": [{"text": prompt}]}]}
    if json_mode:
        body["generationConfig"] = {"responseMimeType": "application/json"}
    errors = []
    for model in models:
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "x-goog-api-key": os.environ["GEMINI_API_KEY"]},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp)["candidates"][0]["content"]["parts"][0]["text"]
        except urllib.error.HTTPError as e:
            if e.code != 429 and e.code < 500:
                raise RuntimeError(f"Gemini HTTP {e.code} ({model}): {e.read()[:500]!r}") from e
            errors.append((model, e.code))
        except (TimeoutError, urllib.error.URLError) as e:  # overloaded models can hang instead of failing
            errors.append((model, str(e)))
    if all(code == 429 for _, code in errors):
        raise QuotaError("Gemini free-tier quota hit")
    raise RuntimeError(f"Gemini unavailable, tried: {errors}")


TOPICS_PROMPT = """Suggest {n} topics for 45-second storytelling videos for """ + AUDIENCE + """:
true, documented mysteries, legends, unexplained events and strange stories from history.
- About half are set in the United States; the rest are stories those viewers know or would search for.
- Each topic is one specific story that names its place, person, ship or event.
- Pick stories with a strong hook and an eerie or surprising ending, known enough to look up but not overused.
- Give each a "viral" score, a whole number from 0 to 100: your honest estimate of how well it would do as a
  Short with these viewers, judged by hook strength, how many of them search for the story and how rarely
  YouTube has covered it. Be strict: most topics score 40 to 75.
- No murders, violent crime or gore (they limit ads), no suicide, abuse or deaths of children, no recent tragedies,
  no living private people, nothing needing health, financial or legal advice.
- Each must have its own English Wikipedia article about that exact story (not just about a place or person
  in it); give the article's exact title.
- None of these stories, which are already used, in any wording:
{avoid}
Each topic line is the article title, a colon, then a short hook with no dates or numbers,
under 90 characters in all.
Return only JSON shaped like:
[{{"topic": "Article title: short hook", "wikipedia": "exact article title", "viral": 60}}]"""
VIRAL = re.compile(r"\s*\[\d{1,3}% viral\]$")  # the score suffix on a topics.txt line


def wikipedia_titles(titles: list[str]) -> set[str]:
    """The given English Wikipedia titles that are real articles (after case fixes and redirects)."""
    if not titles:
        return set()
    req = urllib.request.Request(
        "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
            {"action": "query", "format": "json", "redirects": 1, "titles": "|".join(titles)}),
        headers={"User-Agent": "YT-Shorts-24-7/1.0 (local dashboard)"})  # Wikimedia asks every client for one
    with urllib.request.urlopen(req, timeout=20) as resp:
        q = json.load(resp).get("query", {})
    found = {pg["title"] for pg in q.get("pages", {}).values() if "missing" not in pg and "invalid" not in pg}
    real = set()
    for t in titles:
        name = t
        for step in ("normalized", "redirects"):
            name = next((m["to"] for m in q.get(step, []) if m["from"] == name), name)
        if name in found:
            real.add(t)
    return real


def suggest_topics(avoid: list[str], n: int = 5) -> list[str]:
    """Up to n fresh topics from Gemini, highest estimated virality first, each ending "[82% viral]". Each must
    name a real Wikipedia article: Gemini sometimes invents "true" stories, and narrating one as fact is
    misinformation."""
    raw = gemini(TOPICS_PROMPT.format(n=n * 2, avoid="\n".join(f"- {a}" for a in avoid) or "- (none)"), json_mode=True)
    items = json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw))
    used, picks = [a.casefold() for a in avoid], []
    for item in items if isinstance(items, list) else []:
        topic, wiki = (item.get("topic"), item.get("wikipedia")) if isinstance(item, dict) else (None, None)
        if not isinstance(topic, str) or not isinstance(wiki, str):
            continue
        topic, wiki = topic.strip(), wiki.strip()
        if not topic or not wiki or "\n" in topic + wiki or "|" in wiki:
            continue
        if wiki.casefold() not in topic.casefold():  # the title in the line is what later repeats are caught by
            topic = f"{wiki}: {topic.split(':', 1)[-1].strip()}"  # "Bannack: ..." -> "Bannack, Montana: ..."
        title = re.compile(rf"(?<!\w){re.escape(wiki.casefold())}(?!\w)")
        if len(topic) <= 100 and not any(title.search(u) for u in used):  # same story, any wording
            used.append(topic.casefold())
            viral = item.get("viral")
            picks.append((topic, wiki, round(min(max(viral, 0), 100)) if isinstance(viral, (int, float)) else None))
    real = wikipedia_titles([wiki for _, wiki, _ in picks])
    picks.sort(key=lambda pick: -1 if pick[2] is None else pick[2], reverse=True)
    return [topic if viral is None else f"{topic} [{viral}% viral]" for topic, wiki, viral in picks if wiki in real][:n]


# One picked at random per script: the same opening on every video reads as mass-produced, which YouTube's
# inauthentic content policy demonetizes.
HOOKS = ("an impossible-sounding true fact", "a precise number with its consequence",
         "the question viewers would search", "a warning", 'a line that speaks to "you"')


def write_script(topic: str) -> str:
    return gemini(SCRIPT_PROMPT.format(topic=topic, hook=random.choice(HOOKS))).strip()


def parse_scenes(raw: str) -> dict:
    data = json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw))
    if not isinstance(data, dict) or not isinstance(data.get("title"), str) or not data["title"].strip():
        raise ValueError("missing title")
    tags = data.get("hashtags")
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise ValueError("hashtags must be a list of strings")
    scenes = data.get("scenes")
    if not isinstance(scenes, list) or not 6 <= len(scenes) <= 8:
        raise ValueError("need 6 to 8 scenes")
    for s in scenes:
        if not isinstance(s, dict) or not all(isinstance(s.get(k), str) and s[k].strip()
                                              for k in ("narration", "image_prompt")):
            raise ValueError("each scene needs narration and image_prompt")
    data["caption"] = data["caption"].strip() if isinstance(data.get("caption"), str) else ""  # optional
    return data


def narration_words(data: dict) -> list[str]:
    return re.findall(r"[a-z0-9']+", " ".join(s["narration"] for s in data["scenes"]).lower())


def split_scenes(script: str) -> dict:
    """Retries once if Gemini returns bad JSON or rewords the approved script (it is spoken as-is)."""
    want = narration_words({"scenes": [{"narration": script}]})
    for attempt in (1, 2):
        try:
            data = parse_scenes(gemini(SCENES_PROMPT.format(script=script), json_mode=True))
            if difflib.SequenceMatcher(None, narration_words(data), want).ratio() < 0.97:
                raise ValueError("scene narration does not match the approved script")
            return data
        except ValueError:
            if attempt == 2:
                raise


def _scenes(job: Path) -> dict:
    return json.loads((job / "scenes.json").read_text(encoding="utf-8"))


def narration_text(job: Path) -> str:
    return " ".join(s["narration"].strip() for s in _scenes(job)["scenes"])


def scene_images(job: Path) -> list[Path]:
    return sorted((job / "scenes").glob("[0-9][0-9].*"))


CF_MODEL = "@cf/black-forest-labs/flux-2-klein-4b"  # Cloudflare Workers AI, free tier
IMAGE_W, IMAGE_H = 720, 1280


def image_ext(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    raise ValueError("unknown image format")


def todo(count: int, existing: set[int], only: set[int] | None) -> list[int]:
    if only:
        return sorted(only & set(range(1, count + 1)))
    return [n for n in range(1, count + 1) if n not in existing]


def is_quota(status: int, text: str) -> bool:
    # Only error bodies are searched: a 200 body is a huge base64 image that can contain any word.
    return status == 429 or (status != 200 and any(w in text.lower() for w in ("allocation", "quota")))


def cf_image(prompt: str, ref: Path | None) -> bytes:
    url = f"https://api.cloudflare.com/client/v4/accounts/{os.environ['CF_ACCOUNT_ID']}/ai/run/{CF_MODEL}"
    # (None, value) parts force multipart encoding, which this model requires even without images.
    form = {"prompt": (None, prompt), "width": (None, str(IMAGE_W)), "height": (None, str(IMAGE_H))}
    if ref:
        form["input_image_0"] = (ref.name, ref.read_bytes(), "image/png")
    resp = httpx.post(url, headers={"Authorization": f"Bearer {os.environ['CF_API_TOKEN']}"},
                      files=form, timeout=120)
    if is_quota(resp.status_code, resp.text):
        raise QuotaError("Cloudflare Workers AI free allocation used up")
    if resp.status_code != 200:
        raise RuntimeError(f"Cloudflare HTTP {resp.status_code}: {resp.text[:500]}")
    return base64.b64decode(resp.json()["result"]["image"])


def gen_images(scenes_json: Path, only: set[int] | None = None, on_image=None) -> list[Path]:
    """One 9:16 image per scene, 4 at a time; existing images are kept unless named in only. Every prompt starts
    with style.txt, and ref.png is sent as a character reference when it exists.
    on_image(done, total, scene_number) is called after each saved image, in the order they finish.
    The first failure, or an error from on_image (Cancel), starts no new image: running ones finish and are saved."""
    scenes = json.loads(scenes_json.read_text(encoding="utf-8"))["scenes"]
    out_dir = scenes_json.parent / "scenes"
    out_dir.mkdir(exist_ok=True)
    existing = {int(p.stem) for p in out_dir.glob("[0-9][0-9].*")}
    style = (ROOT / "style.txt").read_text(encoding="utf-8").strip()
    ref = ROOT / "ref.png"
    written, numbers, stop = [], todo(len(scenes), existing, only), threading.Event()

    def one(n: int) -> Path | None:
        if stop.is_set():  # checked here: a worker freed by a failure would otherwise take the next scene
            return None
        try:
            data = cf_image(f"{style} {scenes[n - 1]['image_prompt']}", ref if ref.exists() else None)
            for old in out_dir.glob(f"{n:02d}.*"):
                old.unlink()
            path = out_dir / f"{n:02d}{image_ext(data)}"
            path.write_bytes(data)  # saved as it arrives, so a quota error keeps the others
            return path
        except BaseException:
            stop.set()
            raise

    # ponytail: 4 requests at once; raise it if Cloudflare's rate limit allows more
    with ThreadPoolExecutor(4) as pool:  # leaving the block waits for running images
        futures = {pool.submit(one, n): n for n in numbers}
        try:
            for f in as_completed(futures):
                if path := f.result():
                    written.append(path)
                    if on_image:
                        on_image(len(written), len(numbers), futures[f])
        except BaseException:
            stop.set()
            raise
    return sorted(written)


_tts = None  # (model, voice_state), loaded once: both are slow to build
# ponytail: one narration at a time across all jobs (the CPU is the limit anyway); a model per job to overlap them
_tts_lock = threading.Lock()


def narrate(job: Path) -> Path:
    """Writes narration.wav through a temp file, so the render never reads half of one. A call while the same job
    is narrating waits for that one and keeps its file."""
    global _tts
    out = job / "narration.wav"
    with _tts_lock:
        if out.exists():
            return out
        if _tts is None:
            from pocket_tts import TTSModel
            model = TTSModel.load_model()
            _tts = (model, model.get_state_for_audio_prompt(str(ROOT / os.environ["VOICE_FILE"])))
        model, voice = _tts
        audio = model.generate_audio(voice, narration_text(job))
        if audio.is_floating_point():
            audio = (audio.clamp(-1, 1) * 32767).short()  # 16-bit PCM so stdlib wave can read it
        import scipy.io.wavfile
        tmp = job / "narration.tmp.wav"
        scipy.io.wavfile.write(tmp, model.sample_rate, audio.numpy())
        tmp.replace(out)
    return out


def wav_seconds(path: Path) -> float:
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


TAIL_PAD = 0.5  # seconds added to the last scene; above mpt's 0.1 s margin, so it never loops clip 1


def scene_durations(texts: list[str], total: float) -> list[float]:
    # ponytail: time split by character count; per-scene TTS timing if sync drifts noticeably
    chars = [max(1, len(t)) for t in texts]
    durations = [total * c / sum(chars) for c in chars]
    durations[-1] += TAIL_PAD
    return durations


def image_clip(image: Path, seconds: float, out: Path) -> None:
    """Slow zoom-in clip of exactly `seconds`, 1080x1920. mpt only takes whole-second image slots."""
    frames = max(1, round(seconds * 30))
    zoom = f"min(zoom+{0.1 / frames:.6f},1.1)"
    out.parent.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(image), "-vf",
                    "scale=2160:3840:force_original_aspect_ratio=increase,crop=2160:3840,"
                    f"zoompan=z='{zoom}':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                    ":s=1080x1920:fps=30",
                    "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                    "-pix_fmt", "yuv420p", str(out)], check=True)


def build_render_args(job: Path, clips: list[Path], clip_seconds: int, task_id: str, script: str) -> list[str]:
    args = [str(ROOT / os.environ["MPT_EXE"]), "cli",
            "--video-script", script,
            "--video-terms", "story",  # skips MoneyPrinterTurbo's own LLM call
            "--video-source", "local",
            "--video-materials", ",".join(str(p) for p in clips),
            "--video-concat-mode", "sequential",
            "--video-aspect", "9:16",
            "--video-clip-duration", str(clip_seconds),
            "--custom-audio-file", str(job / "narration.wav"),
            "--subtitle-enabled",
            "--task-id", task_id]
    bgm = os.environ.get("BGM_FILE", "").strip()
    return args + (["--bgm-file", bgm] if bgm else ["--bgm-type", "none"])


def render(job: Path, on_step=None, cancelled=None) -> Path:
    """on_step(text) reports progress for the dashboard; cancelled() stops MoneyPrinterTurbo mid-render."""
    say = on_step or (lambda text: None)
    if not (job / "narration.wav").exists():  # usually made while the images generated (runner.advance)
        say("Narrating with your voice (CPU)…")
        narrate(job)
    texts = [s["narration"] for s in _scenes(job)["scenes"]]
    durations = scene_durations(texts, wav_seconds(job / "narration.wav"))
    say(f"Narration ready: {sum(durations) - TAIL_PAD:.1f} s")
    work = list(zip(scene_images(job), durations))
    clips = [job / "clips" / f"{image.stem}.mp4" for image, _ in work]  # scene order, whichever finishes first
    say(f"Making {len(clips)} zoom clips…")
    with ThreadPoolExecutor(3) as pool:  # ponytail: 3 at once, each ffmpeg already uses several cores
        futures = [pool.submit(image_clip, image, seconds, out) for (image, seconds), out in zip(work, clips)]
        try:
            for k, f in enumerate(as_completed(futures), 1):
                f.result()
                say(f"Zoom clip {k}/{len(clips)} done")  # also the Cancel point
        except BaseException:
            pool.shutdown(cancel_futures=True)  # queued clips never start; running ones end in seconds
            raise
    say("Rendering with MoneyPrinterTurbo (subtitles + music), a few minutes…")
    mpt_home = ROOT / os.environ["MPT_HOME"]
    proc = run_cmd(
        # clip limit above the longest scene, so mpt never trims a scene clip
        build_render_args(job, clips, math.ceil(max(durations)) + 1, str(uuid.uuid4()), narration_text(job)),
        cancelled, text=True, encoding="utf-8", errors="replace",
        env={**os.environ, "MPT_HOME": str(mpt_home), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
    )
    if proc.returncode != 0:
        raise RuntimeError("\n".join(proc.stderr.splitlines()[-20:]))
    result = json.loads(proc.stdout.strip().splitlines()[-1])["result"]
    out = job / "video.mp4"
    shutil.copyfile(mpt_home / result["videos"][0], out)
    return out


def hashtags(tags: list[str]) -> str:
    return " ".join("#" + t.strip().lstrip("#").replace(" ", "") for t in tags if t.strip().lstrip("#"))


def post_title(job: Path) -> str:
    return _scenes(job)["title"].strip()


HYPE = {"amazing", "incredible", "insane", "epic", "unbelievable", "shocking", "crazy", "mind-blowing", "best",
        "everything"}
NOT_NAMES = {"the", "a", "an", "this", "that", "these", "why", "how", "what", "when", "who", "where"}


def title_checks(title: str) -> list[tuple[bool, str]]:
    """Packaging checks for a Shorts title, (passed, message) each: length for the feed (40) and search (60), a name,
    number or date people search for, no hype words, few all-caps words. After youtube-agent-skill's linter (MIT)."""
    words = re.findall(r"[A-Za-z][A-Za-z'-]*|\d+", title)
    n, hype = len(title), sorted({w.lower() for w in words} & HYPE)
    caps = [w for w in words if len(w) > 1 and w.isupper()]
    named = any(w.isdigit() or (w[0].isupper() and not w.isupper() and w.lower() not in NOT_NAMES) for w in words)
    fit = ("the Shorts feed shows it all" if n <= 40 else "the feed cuts it after 40; search shows it all" if n <= 60
           else "search results cut it after 60")
    return [(n <= 60, f"{n} characters: {fit}"),
            (named, "Names a place, person, number or date" if named else
             "No name, number or date: add the one people search for"),
            (not hype, f"Hype words read as clickbait: {', '.join(hype)}" if hype else "No hype words"),
            (len(caps) <= 2, f"Too many all-caps words: {' '.join(caps)}" if len(caps) > 2 else "Normal capitals")]


# Words that commonly cost a video its ads under YouTube's advertiser-friendly guidelines: graphic injury, violent
# crime, self-harm, sexual content, hard drugs, strong profanity.
# ponytail: a word list, not a judge; it misses a graphic scene told in plain words, so reading still counts.
AD_RISK = re.compile(r"\b(blood(?:y|ied)?|gor[ey]|corpses?|decapitated|beheaded|mutilated|dismembered|severed|"
                     r"disembowell?ed|tortured?|butchered|slaughtered|massacred?|entrails|rotting|decomposed|"
                     r"cannibal(?:ism)?|murder(?:s|ed|er|ers)?|killer|stabbed|strangled|suicid(?:e|al)|self-harm|"
                     r"(?:killed|hanged) (?:himself|herself|themselves)|took (?:his|her|their) own life|rape[ds]?|"
                     r"sex(?:ual)?|naked|nude|cocaine|heroin|meth|overdosed?|fuck\w*|shit\w*|bitch\w*|asshole)\b",
                     re.IGNORECASE)


def ad_flags(text: str) -> list[str]:
    """The words in text that can limit ads, lowercased, each once, in order of first use."""
    return list(dict.fromkeys(m.lower() for m in AD_RISK.findall(text)))


def caption(job: Path) -> str:
    """Post description / Instagram caption. Jobs from before captions existed use the title."""
    data = _scenes(job)
    text = f"{(data.get('caption') or data['title']).strip()}\n\n{hashtags(data['hashtags'])}\n\n{CREDIT}"
    (job / "caption.txt").write_text(text, encoding="utf-8")
    return text


def next_action(job: Path) -> str:
    status = get_status(job)
    if status == "clipping":  # clip mode; the steps live in clips.py
        if not (job / "transcript.json").exists():
            return "transcribe"
        return "pick_moments" if not (job / "moments.json").exists() else "cut_clips"
    if status == "script_ok":
        if not (job / "scenes.json").exists():
            return "make_scenes"
        if len(scene_images(job)) < len(_scenes(job)["scenes"]):
            return "make_images"
        return "await_images"
    return {"drafted": "await_script", "images_ok": "render", "rendered": "await_post",
            "clips_ready": "await_clips"}.get(status, "none")
