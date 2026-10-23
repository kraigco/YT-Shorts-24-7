# Design history

The design records this project was built from, oldest first; a later section overrides an earlier one where they differ. File names in them may have moved since: README.md and DESIGN.md describe the current layout.

---

## Shorts Pipeline Design

Date: 2026-10-23
Status: Approved (revised after planning research)

### Goal

Produce original storytelling Shorts for YouTube, Instagram and Facebook with as much automation as the platforms' monetization rules allow, at zero running cost, without loading the local GPU.

### Constraints

- **Monetization-safe.** YouTube's "inauthentic content" policy and Meta's unoriginal-content rules reject mass-produced, unreviewed AI output and judge whole channels. The pipeline keeps two human approval gates (script, scene images) and one final watch before posting. Nothing posts automatically.
- **Zero cost.** Every external service runs on a free tier or locally.
- **Low GPU.** The PC has a GTX 1050 Ti (4 GB). Images and scripts run in the cloud; voice runs on the CPU; video assembly runs locally on the CPU.
- **Windows 10 PC** with Python 3.12 and FFmpeg installed, running only while the PC is on.

### Content

- Niche: one storytelling series (e.g. real historical mysteries, local folklore).
- Narration: the user's own voice, cloned from a 10–15 s sample.
- Visuals: AI images in one fixed art style, one per scene, slow-zoom motion.
- Every upload is marked as altered/synthetic content (YouTube) and "AI info" (Meta).
- Every caption credits the voice model: `Voice: Kyutai Pocket TTS (CC-BY-4.0)`.

### Stack

| Step | Tool | Runs | Cost |
|---|---|---|---|
| Script, scene split, title, hashtags | Gemini API free tier, model from `GEMINI_MODEL` (default `gemini-flash-latest`) | Cloud | $0 |
| Scene images | Cloudflare Workers AI `@cf/black-forest-labs/flux-2-klein-4b`, 720×1280, optional character reference image | Cloud | $0: ~160 neurons per image against 10,000 free per day (~60 images) |
| Narration | PocketTTS (`pocket-tts`, Kyutai, CPU-only, voice cloning, CC-BY-4.0) | Local CPU | $0 |
| Assembly, subtitles, music | MoneyPrinterTurbo CLI (`mpt cli`) with `--custom-audio-file`, `--video-source local`, Whisper subtitles | Local CPU | $0 |
| Review + notifications | Telegram bot | Local | $0 |
| Music | YouTube Audio Library tracks in MoneyPrinterTurbo's `storage/bgm` | Local | $0 |

Not used: ElevenLabs (paid), Upload-Post (paid), Supabase (no benefit while rendering stays on the PC), VoiceStudio's OmniVoice weights (non-commercial), `flux-1-schnell` (square output only).

### Flow

1. **Topic.** At `DAILY_TIME` each day, the bot takes the first line of `topics.txt` and removes it. `/new <topic>` starts one immediately.
2. **Script.** Gemini writes a 130–160 word story script. The bot sends it with Approve / Edit / Reject. Edit means the user replies with the rewritten text.
3. **Scenes.** On approval, Gemini splits the script into 6–8 scenes of similar length, each `{narration, image_prompt}`, plus a title and hashtags. Saved as `scenes.json`.
4. **Images.** `tools/gen_images.py` generates one 720×1280 image per scene, prefixing every prompt with `style.txt` and sending `ref.png` as a character reference when it exists. The bot sends an album, then one message per scene with Regenerate / New prompt buttons, and one Approve all button. Regeneration reruns only the named scenes.
5. **Narration.** PocketTTS reads the scenes' narration, joined, in the cloned voice and writes `narration.wav`.
6. **Render.** Each scene image becomes a slow-zoom clip (FFmpeg, CPU) lasting its share of the narration, split by narration length. The bot runs `mpt cli` (pinned to 1.3.9) with the narration as `--custom-audio-file`, the clips in order as `--video-materials`, `--video-concat-mode sequential` and `--video-aspect 9:16`. Subtitles come from Whisper. A track from `storage/bgm` is used as `--bgm-file`. The output is copied to `video.mp4`. MoneyPrinterTurbo's own image mode is not used because it only gives each image a whole-second slot, which cut off the last scene.
7. **Final check.** The bot sends the video and the caption (title, hashtags, voice credit) plus a reminder to tick the AI disclosure boxes. The user posts manually and taps Done.

### Components

- `pipeline.py`: env loading, job folders and status, Gemini calls, scene parsing, narration, render, and `next_action()` for resuming.
- `tools/gen_images.py`: Cloudflare image generation; since merged into `pipeline.py` as `gen_images()`, which skips existing images unless named in `only`.
- `bot.py`: the Telegram bot was replaced by the local web dashboard (`web.py`); see `2026-10-23-web-dashboard-design.md`.
- `.claude/skills/scene-images/SKILL.md`: a Claude Code skill. Given a script, Claude writes `scenes.json`, runs `gen_images.py`, shows the images, and regenerates rejected scenes.
- `style.txt`: fixed art style and character descriptions, shared by the bot and the skill. `ref.png` is an optional character reference image, under 512×512.
- `topics.txt`: topic backlog, one per line.
- `.env.example`: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_USER_ID`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `CF_ACCOUNT_ID`, `CF_API_TOKEN`, `VOICE_FILE`, `MPT_EXE`, `MPT_HOME`, `BGM_FILE`, `DAILY_TIME`.
- `test_pipeline.py`: offline tests (see Testing).

### Job state

Each job lives in `jobs/<YYYY-MM-DD>-<slug>/`:

```
script.txt
scenes.json
scenes/01.png ... 08.jpg
narration.wav
video.mp4
caption.txt
status          # drafted | script_ok | images_ok | rendered | done | rejected
```

No database. The `status` file is the single source of truth. Each step writes its output before advancing `status`. Slugs contain only `a-z`, `0-9` and `-`, max 40 characters, so paths are safe in comma-separated CLI arguments and in Telegram callback data (64-byte limit).

### Error handling

- **Crash or restart:** on startup the bot resumes every job from `next_action()`.
- **Free-tier quota hit (Gemini or Cloudflare):** the step raises `QuotaError`. The bot messages "quota hit, retrying tomorrow" and leaves the status unchanged. The next daily run resumes it.
- **Malformed Gemini output:** retried once, then reported to the user.
- **`mpt cli` fails:** the bot sends the last 20 lines of its stderr. The status stays `images_ok`, so `/retry <slug>` reruns render.
- **Bad image:** handled by the human Regenerate gate.

### Security

- MoneyPrinterTurbo runs as a CLI subprocess with list arguments (no shell). No server port is opened.
- The bot ignores every Telegram user except `TELEGRAM_USER_ID`.
- Secrets live in `.env`, which is git-ignored along with `jobs/`, `mpt_home/`, `voice/` and the virtual environments.

### Testing

`test_pipeline.py` uses plain `assert`s and makes no live API calls. It covers:
- Scene JSON parsing, including fenced or malformed output.
- Slug safety.
- `--only` skip logic.
- Image file extension detection.
- Clip-duration math.
- Render argument building with paths containing spaces.
- `next_action()` for every status.
- Callback-data length.

After that, one manual end-to-end run produces a single test Short.

### Out of scope

- Automatic posting.
- Image-to-video animation (add when a free option exists).
- Long-form compilations (add after 10+ approved Shorts).
- Cloud hosting and Supabase.
- Exact per-scene speech timing. Scene lengths are estimated from narration length; switch to per-scene narration if drift is noticeable.

---

## Web Dashboard Design (MVP)

Date: 2026-10-23
Status: Built directly to MVP at the user's request ("proceed until MVP"); this spec records the decisions.

### Goal

Replace the Telegram bot with a local web dashboard for the same pipeline. The user reviews scripts, scene images and finished videos in the browser on this PC.

### Decisions

- **Local only.** The server binds to `127.0.0.1` on `DASHBOARD_PORT` (default `8765`) and opens the browser on start. There is no login because nothing outside the PC can reach it.
- **No new dependencies.** It uses Python's stdlib `http.server` (`ThreadingHTTPServer`) and server-rendered HTML forms that post and then redirect. The only JavaScript is none: busy pages refresh themselves with `<meta http-equiv="refresh">`.
- **Telegram removed.** `bot.py`, `run_bot.bat`, `python-telegram-bot` and the `TELEGRAM_*` settings are deleted. `httpx` becomes an explicit requirement (it was previously pulled in by the bot library).
- **`runner.py`** holds the orchestration that used to live in `bot.py`, with no UI code:
  - `advance`, `regen_scene`, `daily`, the `BUSY` guard (now thread-safe) and `ALLOWED` actions per status.
  - Messages that used to go to Telegram (errors, quota hits) are written to `jobs/<job>/note.txt` and shown on the job page.
- **`web.py`** handles HTTP and HTML only. Every action calls `runner`. Slow steps run in background threads.
- **Daily topic.** A scheduler thread checks every 30 s. It runs once per day at or after `DAILY_TIME` and records the date in `jobs/.last_daily`, so a PC that was off or asleep at that time still gets its daily run when the dashboard starts.

### Pages

- **`/`**
  - New-topic form.
  - `topics.txt` editor.
  - Jobs list, newest first, showing status, next step, busy flag and note.
- **`/job/<name>`**, by status:
  - `drafted`: editable script. Buttons: Approve (saves edits first) and Reject.
  - `script_ok`: scene grid. Each scene shows its image, narration line and editable prompt, with a Regenerate button. At the bottom: Approve all images and Reject.
  - `images_ok`: rendering progress, or a Retry button after a failure.
  - `rendered`: video player (Range requests supported, so seeking works), caption to copy, AI-disclosure reminder. Buttons: Mark posted and Reject.
  - `done` / `rejected`: read-only.
  - Any status: a Retry button when the job is stalled (quota or error) and not busy.
- **`/files/<job>/<path>`** serves images and video from inside that job folder only.

### Security

- Requests must carry a `Host` of `127.0.0.1:<port>` or `localhost:<port>`. This blocks DNS rebinding.
- A POST with an `Origin` header that isn't the dashboard's own origin is rejected. This blocks other websites from submitting forms to it (cross-site request forgery).
- All dynamic text is HTML-escaped. Gemini output and prompts are untrusted.
- Job names must match `[0-9a-z-]+`. File paths are resolved and must stay inside the job folder.

### Testing

Plain-assert tests in `test_runner.py` and `test_web.py`, alongside the existing `test_pipeline.py`:
- **Runner:** allowed actions, the busy guard, reject during render, regenerate quota note, daily survives a bad job, `pop_topic`, `daily_due`.
- **Web:** run against a real server on an ephemeral port. Covers escaping, a cross-site POST returning 403, a bad `Host` returning 403, path traversal returning 404, and a video Range request returning 206.

### Out of scope

- Access from a phone or any other device.
- Login.
- Push notifications.
- Automatic posting.

---

## Cancel button and clip mode

Approved in chat on 2026-10-24 ("go ahead and proceed to the plan you have").

### Cancel

- A busy job page shows **Cancel**. Pressing it sets a per-job flag (`runner.CANCEL`); the page then says it is stopping.
- The running step stops at its next safe point: every progress line, every image, every Whisper segment,
  and once a second while an external program (MoneyPrinterTurbo, ffmpeg) runs. External programs are killed
  with their whole process tree (`taskkill /T /F`).
- Finished work is kept. Status does not change. The note says "Cancelled…", and the page offers Retry and Reject.
- Startup recovery and the daily run do not restart a cancelled job.
- Reject while busy also cancels the running step.

### Clip mode (official clipping campaigns)

For campaigns (e.g. Whop Content Rewards) that supply their own footage and pay per view. Not for ripping
streams: the source must be a file the campaign gave you.

Flow: `clipping` (automatic) → `clips_ready` (you) → `done` / `rejected`.

1. **Source**: drop the campaign's video into `inbox/`. Home → New clips: pick the file, a layout
   (`fit`: whole frame on a blurred background, default; `fill`: crop to fill), optional campaign rules for
   Gemini, optional text added to every caption (e.g. `#ad @creator`). The file moves into the job folder as
   `source.<ext>`.
2. **Transcribe**: faster-whisper `small`, CPU int8, word timestamps, VAD → `transcript.json`.
3. **Pick**: Gemini reads the timestamped transcript and returns up to 5 moments of 20–60 s with a hook title
   and hashtags → validated (15–90 s, inside the video, no overlaps, sorted) → `moments.json`. One retry.
4. **Cut**: ffmpeg per moment: 1080×1920, layout filter, burned word captions (ASS, ≤3 words per line,
   Arial Black) → `clips/<start_ms>-<end_ms>.mp4`, written to a `.part` file first.
5. **Review**: each clip with its caption; Drop/Restore per clip; Pick again (new Gemini pick, transcript
   kept); Mark posted; Reject. Reminder: turn on the platform's paid-promotion label and submit links to the
   campaign yourself. No auto-posting.

Separate accounts from the storytelling channel, so clips never count against its originality review.
