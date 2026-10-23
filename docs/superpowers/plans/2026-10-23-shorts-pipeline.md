# Shorts Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Telegram-driven pipeline on a Windows PC that turns a topic into a reviewed, monetization-safe storytelling Short at zero running cost.

**Architecture:** `pipeline.py` holds every step as a plain function over a job folder (`jobs/<date>-<slug>/`) whose `status` file drives resumption. `tools/gen_images.py` generates scene images through Cloudflare Workers AI and is shared by the bot and a Claude Code skill. `bot.py` wires the steps to Telegram approval buttons. MoneyPrinterTurbo is installed in its own venv and called as a CLI subprocess.

**Tech Stack:** Python 3.12, `python-telegram-bot[job-queue]` (brings `httpx`), `pocket-tts`, `scipy`, stdlib `urllib`/`wave`/`json`/`subprocess`; MoneyPrinterTurbo `mpt` package in a separate venv; Gemini REST API; Cloudflare Workers AI REST API.

**Spec:** `docs/superpowers/specs/2026-10-23-shorts-pipeline-design.md`

## Global Constraints

- Python 3.12 for both venvs: `.venv` (this project) and `.mpt-venv` (MoneyPrinterTurbo). Never install `mpt` into `.venv`.
- No new dependencies beyond `python-telegram-bot[job-queue]`, `pocket-tts` and `scipy`. Use `httpx` (already a PTB dependency) for multipart and stdlib `urllib` elsewhere.
- Image model `@cf/black-forest-labs/flux-2-klein-4b`, `width=720`, `height=1280`, multipart form. Optional reference image field `input_image_0` from `ref.png`.
- Gemini endpoint `https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent`, header `x-goog-api-key`. Default `GEMINI_MODEL=gemini-flash-latest`.
- Statuses exactly: `drafted`, `script_ok`, `images_ok`, `rendered`, `done`, `rejected`.
- Slugs: `[a-z0-9-]` only, max 40 characters.
- Scenes: 6 to 8 per job. Script: 130–160 words.
- Caption ends with the line `Voice: Kyutai Pocket TTS (CC-BY-4.0)`.
- Subprocesses use list arguments and never `shell=True`.
- Tests: plain `assert` functions in `test_pipeline.py`, run with `.venv\Scripts\python test_pipeline.py`. No live network calls in tests.
- Git-ignore `.env`, `jobs/`, `mpt_home/`, `voice/`, `.venv/`, `.mpt-venv/`, `ref.png`.

## Review Focus

1. Gemini wraps JSON in ```` ```json ```` fences or returns 5 or 9 scenes. Expect: fences are stripped, the wrong count raises `ValueError`, and one retry follows. (Task 2)
2. A topic containing commas or quotes ("Who, or What, Lives Here?") reaches `--video-materials`, which is comma-separated. Expect: the slug has no commas, so image paths split cleanly. (Task 1, Task 4)
3. The repo path contains a space (`C:\Users\Gaming PC\...`). Expect: every render argument stays one list element and the path survives intact. (Task 4)
4. The daily free quota is exhausted mid-job (Cloudflare or Gemini returns 429). Expect: `QuotaError`, status unchanged, already-saved images kept. (Task 2, Task 3)
5. The longest slug plus a scene number in Telegram callback data. Expect: 64 bytes or fewer, or Telegram rejects the button. (Task 6)

---

### Task 1: Project scaffold and job state

**Files:**
- Create: `pipeline.py`, `test_pipeline.py`, `requirements.txt`, `.gitignore`, `.env.example`, `topics.txt`, `style.txt`

**Interfaces:**
- Produces:
  - `ROOT: Path` (the repo dir) and `JOBS: Path = ROOT / "jobs"`.
  - `STATUSES = ("drafted", "script_ok", "images_ok", "rendered", "done", "rejected")`.
  - `class QuotaError(Exception)`.
  - `load_env(path: Path = ROOT / ".env") -> None`: sets `os.environ` from `KEY=VALUE` lines without overriding existing vars, skipping blanks and `#` lines.
  - `slugify(text: str) -> str`.
  - `new_job(topic: str, today: date | None = None) -> Path`: creates `JOBS/f"{today:%Y-%m-%d}-{slugify(topic)}"`, appends `-2`, `-3` if taken, writes `topic.txt`, and sets status `drafted`.
  - `get_status(job: Path) -> str` and `set_status(job: Path, status: str) -> None`: the setter raises `ValueError` for a status outside `STATUSES`.

- [ ] **Step 1: Write failing tests**

```python
def test_slugify():
    assert slugify("Who, or What, Lives Here?") == "who-or-what-lives-here"
    assert slugify("!!!") == "untitled"
    s = slugify("a" * 100)
    assert len(s) <= 40 and not s.endswith("-")

def test_job_status():
    import tempfile, pipeline
    with tempfile.TemporaryDirectory() as d:
        pipeline.JOBS = Path(d)
        j1 = new_job("The Lost Ship", date(2026, 10, 23))
        j2 = new_job("The Lost Ship", date(2026, 10, 23))
        assert j1.name == "2026-10-23-the-lost-ship" and j2.name.endswith("-2")
        assert get_status(j1) == "drafted"
        set_status(j1, "script_ok"); assert get_status(j1) == "script_ok"
        try: set_status(j1, "bogus"); assert False
        except ValueError: pass
```

`test_pipeline.py` starts with `import json, os` / `from datetime import date` / `from pathlib import Path` / `from pipeline import *`. At the bottom it runs every `test_*` function in the module and prints `OK <n> tests`.

- [ ] **Step 2: Run and confirm failure.** `python -m venv .venv`, then `.venv\Scripts\python test_pipeline.py`. Expected: `ImportError` / `NameError`.
- [ ] **Step 3: Implement the Task 1 interfaces in `pipeline.py`.** `new_job` reads `pipeline.JOBS` at call time so tests can redirect it.
- [ ] **Step 4: Add the support files:**
  - `requirements.txt`: `python-telegram-bot[job-queue]>=22`, `pocket-tts>=4`, `scipy`.
  - `.gitignore`: the entries from Global Constraints.
  - `.env.example`: the keys from the spec's Components list with empty values, plus `GEMINI_MODEL=gemini-flash-latest` and `DAILY_TIME=09:00`.
  - `topics.txt`: three sample topics.
  - `style.txt`: one line, e.g. `Moody painterly illustration, muted teal and amber palette, cinematic lighting, vertical composition, no text.`
- [ ] **Step 5: Run tests.** `.venv\Scripts\pip install -r requirements.txt`, then `.venv\Scripts\python test_pipeline.py`. Expected: `OK 2 tests`.
- [ ] **Step 6: Commit.** `git add -A && git commit -m "feat: job state and project scaffold"`

### Task 2: Script and scene generation (Gemini)

**Files:**
- Modify: `pipeline.py`, `test_pipeline.py`

**Interfaces:**
- Consumes: `QuotaError` and `load_env` from Task 1.
- Produces:
  - `gemini(prompt: str, json_mode: bool = False) -> str`: returns `candidates[0].content.parts[0].text`. `json_mode` sets `generationConfig.responseMimeType = "application/json"`. HTTP 429 raises `QuotaError`.
  - `write_script(topic: str) -> str`.
  - `parse_scenes(raw: str) -> dict`: returns `{"title": str, "hashtags": list[str], "scenes": [{"narration": str, "image_prompt": str}, ...]}`.
  - `split_scenes(script: str) -> dict`: calls `parse_scenes` and retries once on `ValueError`.

- [ ] **Step 1: Write failing tests**

```python
GOOD = {"title": "T", "hashtags": ["a", "b"],
        "scenes": [{"narration": f"n{i}", "image_prompt": f"p{i}"} for i in range(6)]}

def test_parse_scenes():
    assert parse_scenes(json.dumps(GOOD))["title"] == "T"
    fenced = "```json\n" + json.dumps(GOOD) + "\n```"
    assert len(parse_scenes(fenced)["scenes"]) == 6
    for bad in ["not json", json.dumps({**GOOD, "scenes": GOOD["scenes"][:5]}),
                json.dumps({**GOOD, "scenes": GOOD["scenes"] * 2}),
                json.dumps({**GOOD, "scenes": [{"narration": "", "image_prompt": "p"}] * 6})]:
        try: parse_scenes(bad); assert False, bad
        except ValueError: pass
```

- [ ] **Step 2: Run and confirm failure.** Expected: `NameError: parse_scenes`.
- [ ] **Step 3: Implement the four functions.** `json.JSONDecodeError` is already a `ValueError`. The two prompts must say:
  - **Script:** a 130–160 word spoken story about `{topic}` for a vertical Short. Hook in the first sentence. Plain narration only (no headings, emojis or stage directions). No health, financial or legal advice. End on a line that invites a follow for the next story.
  - **Scenes:** split this exact script into 6–8 consecutive scenes of similar length, keeping the original wording. Each scene gets an `image_prompt` describing one vertical illustration with no text in it. Also return a `title` (max 70 characters) and 3–5 `hashtags` without `#`. Return only JSON in the shape above.
- [ ] **Step 4: Run tests.** Expected: `OK 3 tests`.
- [ ] **Step 5: Live check.** Add `GEMINI_API_KEY` to `.env`, then run `.venv\Scripts\python -c "import pipeline as p; p.load_env(); s=p.write_script('The lighthouse keeper who vanished'); print(s); print(p.split_scenes(s))"`. Expected: a story of about 150 words, then a dict with 6–8 scenes.
- [ ] **Step 6: Commit.** `git commit -am "feat: gemini script and scene split"`

### Task 3: Scene image generator

**Files:**
- Create: `tools/gen_images.py`
- Modify: `test_pipeline.py`

**Interfaces:**
- Consumes: `QuotaError` and `load_env` from `pipeline`. The script inserts the repo root into `sys.path` so `python tools/gen_images.py` works.
- Produces:
  - `MODEL = "@cf/black-forest-labs/flux-2-klein-4b"`, `WIDTH, HEIGHT = 720, 1280`.
  - `image_ext(data: bytes) -> str`: `.png` for the `\x89PNG` magic bytes, `.jpg` for `\xff\xd8\xff`, otherwise `ValueError`.
  - `todo(count: int, existing: set[int], only: set[int] | None) -> list[int]`: 1-based scene numbers to generate. With `only`, returns `sorted(only & {1..count})`; otherwise the numbers missing from `existing`.
  - `generate(prompt: str, ref: Path | None) -> bytes`.
  - `run(scenes_json: Path, only: set[int] | None = None) -> list[Path]`: writes `scenes/NN<ext>` next to `scenes_json` and returns the written paths.
  - `main(argv: list[str] | None = None) -> int`: CLI taking `scenes_json` and `--only 3,5`.

- [ ] **Step 1: Write failing tests**

```python
from tools.gen_images import image_ext, todo

def test_image_ext():
    assert image_ext(b"\x89PNG\r\n\x1a\n...") == ".png"
    assert image_ext(b"\xff\xd8\xff\xe0...") == ".jpg"
    try: image_ext(b"GIF89a"); assert False
    except ValueError: pass

def test_todo():
    assert todo(8, {1, 2, 3}, None) == [4, 5, 6, 7, 8]
    assert todo(8, {1, 2, 3, 4, 5, 6, 7, 8}, None) == []
    assert todo(8, set(range(1, 9)), {3, 5, 99}) == [3, 5]
```

- [ ] **Step 2: Run and confirm failure.** Expected: `ModuleNotFoundError: tools.gen_images`.
- [ ] **Step 3: Implement.**
  - **Request:** `generate` POSTs to `https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{MODEL}` with `Authorization: Bearer {CF_API_TOKEN}`. Use `httpx` multipart: `data={"prompt", "width", "height"}`, plus `files={"input_image_0": ref bytes}` when `ref` is set. Use a 120 s timeout.
  - **Response:** decode `result.image` from base64.
  - **Quota:** HTTP 429, or `"allocation"`/`"quota"` in a lowercased error body, raises `QuotaError`.
  - **Prompt:** `style.txt` + `" "` + scene `image_prompt`. Use `ref.png` from the repo root if it exists.
  - **Writing files:** before writing scene N, delete any existing `scenes/NN.*`. Save each image as soon as it arrives, so a quota error mid-run keeps the earlier ones.
- [ ] **Step 4: Run tests.** Expected: `OK 5 tests`.
- [ ] **Step 5: Live check.** Add `CF_ACCOUNT_ID` and `CF_API_TOKEN` (token with the Workers AI permission) to `.env`. Save Task 2's live output as `jobs/test/scenes.json`, then run `.venv\Scripts\python tools/gen_images.py jobs/test/scenes.json`. Expected: 6–8 vertical images in `jobs/test/scenes/`. Re-running generates nothing; `--only 2` regenerates only `02`.
- [ ] **Step 6: Commit.** `git add tools test_pipeline.py && git commit -m "feat: cloudflare scene image generator"`

### Task 4: Narration, render and caption

**Files:**
- Modify: `pipeline.py`, `test_pipeline.py`

**Interfaces:**
- Consumes: the `scenes.json` shape from Task 2 and `scenes/NN.*` from Task 3.
- Produces:
  - `scene_images(job: Path) -> list[Path]`: `scenes/NN.*` sorted by NN.
  - `narrate(job: Path) -> Path`: writes `narration.wav` from the scenes' narration joined with spaces. Uses `TTSModel.load_model()` and `get_state_for_audio_prompt(VOICE_FILE)`, both cached at module level and imported lazily. Writes with `scipy.io.wavfile.write(path, model.sample_rate, audio.numpy())`.
  - `wav_seconds(path: Path) -> float`: stdlib `wave`.
  - `clip_duration(audio_seconds: float, scenes: int) -> int`: `max(1, ceil(audio_seconds / scenes))`.
  - `build_render_args(job: Path, images: list[Path], clip_seconds: int, task_id: str, script: str) -> list[str]`.
  - `render(job: Path) -> Path`: narrates if `narration.wav` is missing, runs `mpt cli`, and copies `result["videos"][0]` to `job / "video.mp4"`. On a non-zero exit it raises `RuntimeError` holding the last 20 stderr lines.
  - `caption(job: Path) -> str`: title, a blank line, `#tag` list, a blank line, then the credit line. Also writes `caption.txt`.

- [ ] **Step 1: Write failing tests**

```python
def test_clip_duration():
    assert clip_duration(50.2, 8) == 7
    assert clip_duration(48.0, 8) == 6
    assert clip_duration(0.5, 8) == 1

def test_render_args_spaces():
    job = Path(r"C:\Users\Gaming PC\jobs\2026-10-23-x")
    imgs = [job / "scenes" / "01.png", job / "scenes" / "02.jpg"]
    os.environ["MPT_EXE"] = r"C:\Users\Gaming PC\.mpt-venv\Scripts\mpt.exe"
    os.environ["BGM_FILE"] = ""
    a = build_render_args(job, imgs, 7, "tid", "Once, a keeper said \"no\".")
    assert a[a.index("--video-script") + 1] == "Once, a keeper said \"no\"."
    assert a[0] == os.environ["MPT_EXE"] and a[1] == "cli"
    assert a[a.index("--video-materials") + 1] == ",".join(str(p) for p in imgs)
    assert a[a.index("--custom-audio-file") + 1] == str(job / "narration.wav")
    assert a[a.index("--video-clip-duration") + 1] == "7"
    assert a[a.index("--bgm-type") + 1] == "none"

def test_caption():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "scenes.json").write_text(json.dumps(GOOD))
        c = caption(Path(d))
        assert c.startswith("T\n\n#a #b") and c.endswith("Voice: Kyutai Pocket TTS (CC-BY-4.0)")
```

- [ ] **Step 2: Run and confirm failure.**
- [ ] **Step 3: Implement.** `build_render_args` returns:

  `[MPT_EXE, "cli", "--video-script", script, "--video-terms", "story", "--video-source", "local", "--video-materials", <comma-joined image paths>, "--video-concat-mode", "sequential", "--video-aspect", "portrait", "--image-motion", "zoom", "--video-clip-duration", str(clip_seconds), "--custom-audio-file", str(job/"narration.wav"), "--subtitle-enabled", "--task-id", task_id]`

  Then append `["--bgm-file", BGM_FILE]` if `BGM_FILE` is set, else `["--bgm-type", "none"]`.
  - `--video-terms story` stops MoneyPrinterTurbo from calling its own LLM.
  - `render` runs with `env={**os.environ, "MPT_HOME": MPT_HOME}` and a fresh `uuid4` task ID. It parses the last stdout line as JSON.
  - `render` passes the scenes' narration joined with spaces as `script`, the same text `narrate` speaks.
- [ ] **Step 4: Run tests.** Expected: `OK 8 tests`.
- [ ] **Step 5: Commit.** `git commit -am "feat: narration, render args and caption"`

### Task 5: Resume logic

**Files:**
- Modify: `pipeline.py`, `test_pipeline.py`

**Interfaces:**
- Produces: `next_action(job: Path) -> str`, returning one of these values:

| status | condition | returns |
|---|---|---|
| `drafted` | | `await_script` |
| `script_ok` | no `scenes.json` | `make_scenes` |
| `script_ok` | fewer images than scenes | `make_images` |
| `script_ok` | all images present | `await_images` |
| `images_ok` | | `render` |
| `rendered` | | `await_post` |
| `done`, `rejected` | | `none` |

- [ ] **Step 1: Write a failing test** that builds a temporary job for each row above and asserts the returned value.
- [ ] **Step 2: Run and confirm failure.**
- [ ] **Step 3: Implement `next_action`.**
- [ ] **Step 4: Run tests.** Expected: `OK 9 tests`.
- [ ] **Step 5: Commit.** `git commit -am "feat: job resume logic"`

### Task 6: Telegram bot

**Files:**
- Create: `bot.py`
- Modify: `test_pipeline.py`

**Interfaces:**
- Consumes: everything from Tasks 1–5 and `tools.gen_images.run`.
- Produces:
  - `cb(action: str, slug: str, n: int | None = None) -> str`: callback data `action:slug[:n]`.
  - `main() -> None`.

- [ ] **Step 1: Write a failing test**

```python
def test_callback_fits():
    from bot import cb
    longest = "2026-10-23-" + "a" * 40 + "-99"
    for action in ("ok", "edit", "no", "regen", "prompt", "imgs_ok", "done"):
        assert len(cb(action, longest, 8).encode()) <= 64
```

- [ ] **Step 2: Run and confirm failure.**
- [ ] **Step 3: Implement `bot.py`:**
  - **Owner check:** every handler first checks `update.effective_user.id == int(TELEGRAM_USER_ID)` and silently ignores everyone else.
  - **Commands:** `/new <topic>`, `/retry <slug>`, and `/status` (lists jobs that aren't `done`/`rejected` with their `next_action`).
  - **Daily job:** `job_queue.run_daily` at `DAILY_TIME`, in the PC's local timezone (`datetime.now().astimezone().tzinfo`). It pops the first line of `topics.txt`.
  - **On startup:** call `advance()` for every job.
  - **`advance(job)`:** loops on `next_action`:
    - `make_scenes`: save `split_scenes(script)` to `scenes.json`.
    - `make_images`: call `run(scenes.json)`.
    - `await_script`: send `script.txt` with ok / edit / no buttons.
    - `await_images`: send a media-group album, then one message per scene (narration line, regen / prompt buttons), then an imgs_ok button.
    - `render`: run `render`, set status `rendered`, then fall through to `await_post`.
    - `await_post`: send the video plus `caption()` plus the reminder: "Before posting: YouTube → Altered content = Yes. Instagram/Facebook → AI info on."
  - **Threading:** slow calls (`split_scenes`, `run`, `render`) go through `asyncio.to_thread`.
  - **`QuotaError`:** send "quota hit, retrying tomorrow" and stop advancing that job.
  - **`RuntimeError` from render:** send its message (the stderr tail).
  - **Edit and New prompt:** store `context.user_data["await"] = (kind, slug, n)`. The next text message replaces `script.txt` (and resends it) or that scene's `image_prompt` (then regenerates with `only={n}`).
  - **No / Done:** set `rejected` / `done`.
- [ ] **Step 4: Run tests.** Expected: `OK 10 tests`.
- [ ] **Step 5: Smoke test.** Create the bot with `@BotFather`, then fill in `TELEGRAM_BOT_TOKEN` and `TELEGRAM_USER_ID` in `.env`. Run `.venv\Scripts\python bot.py`, then send `/new The lighthouse keeper who vanished`. Expected: script message with buttons → after Approve, album and per-scene buttons → after Regenerate on scene 2, only image 2 changes. Render is verified in Task 8.
- [ ] **Step 6: Commit.** `git add bot.py test_pipeline.py && git commit -m "feat: telegram review bot"`

### Task 7: Scene-images Claude Code skill

**Files:**
- Create: `.claude/skills/scene-images/SKILL.md`

- [ ] **Step 1: Write the skill.**
  - **Frontmatter:** `name: scene-images`. Description: generates 9:16 scene images for a Short from a script or topic via Cloudflare `flux-2-klein-4b`, for use in MoneyPrinterTurbo videos.
  - **Body steps:**
    1. Create the job with `python -c "import pipeline; print(pipeline.new_job('<topic>'))"`.
    2. Write `script.txt` and a `scenes.json` matching the shape in `parse_scenes`, with 6–8 scenes.
    3. Run `.venv\Scripts\python tools/gen_images.py <job>/scenes.json`.
    4. Read each image file and show it to the user.
    5. Rewrite the `image_prompt` for each rejected scene and rerun with `--only`.
    6. When the user approves, run `python -c "import pipeline as p; p.set_status(p.Path(r'<job>'), 'images_ok')"` so the bot renders it.
  - **Rules:** keep `style.txt` as the prefix. No real people's likeness. No text in images.
- [ ] **Step 2: Verify.** In Claude Code, ask "make scene images for: The lighthouse keeper who vanished". Expected: the skill triggers, images appear in `jobs/…/scenes/`, and a regenerate request touches only that scene.
- [ ] **Step 3: Commit.** `git add .claude && git commit -m "feat: scene-images skill"`

### Task 8: MoneyPrinterTurbo, voice setup and end-to-end run

**Files:**
- Create: `README.md` (replace the stub with these setup steps), `run_bot.bat`

- [ ] **Step 1: Install MoneyPrinterTurbo.**
  1. Run `py -3.12 -m venv .mpt-venv`, then `.mpt-venv\Scripts\pip install mpt`.
  2. Set `MPT_HOME=<repo>\mpt_home` and run `.mpt-venv\Scripts\mpt.exe cli --help` once, which creates `mpt_home\config.toml`.
  3. In `mpt_home\config.toml`, set `[app] subtitle_provider = "whisper"` and `[whisper] model_size = "small"`, `device = "cpu"`, `compute_type = "int8"`.
  4. Fill `MPT_EXE` and `MPT_HOME` in `.env`.
- [ ] **Step 2: Set up music.** Put 3–5 YouTube Audio Library tracks in `mpt_home\storage\bgm\` and set `BGM_FILE` to one filename.
- [ ] **Step 3: Set up the voice.**
  1. Accept the `kyutai/pocket-tts` terms on Hugging Face, then run `.venv\Scripts\hf auth login`.
  2. Record 10–15 s of clean speech to `voice\me.wav`.
  3. Export the voice to `voice\me.safetensors` (check `.venv\Scripts\pocket-tts export-voice --help` for the argument order) and set `VOICE_FILE=voice\me.safetensors`.
  4. Check the export: `.venv\Scripts\pocket-tts generate --voice voice\me.safetensors --text "Test one two."` should sound like you.
- [ ] **Step 4: End-to-end run.** Run `bot.py`, send `/new <topic>`, and approve the script and the images. Expected within about 5 minutes:
  - The bot sends a 9:16 MP4 with your voice, subtitles, music, and each image shown once in order.
  - It sends the caption with the credit line.
  - Task Manager shows the GPU near idle throughout.
- [ ] **Step 5: Autostart.** Create `run_bot.bat` (`cd /d %~dp0 && .venv\Scripts\python bot.py`) and register it from a `cmd` prompt in the repo folder with `schtasks /create /tn ShortsBot /tr "\"%CD%\run_bot.bat\"" /sc onlogon`.
- [ ] **Step 6: Commit.** `git add README.md run_bot.bat && git commit -m "docs: setup and autostart"`
