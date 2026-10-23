# YT-Shorts-24-7

Turns a topic into a storytelling Short at $0 running cost, with your approval at every step:

1. **Topic:** taken from `topics.txt` each day, or typed into the dashboard.
2. **Script:** written by Gemini. You approve or edit it.
3. **Scene images:** 6–8 per video, from Cloudflare. You approve or redo each one.
4. **Narration:** your cloned voice, made by PocketTTS on the CPU.
5. **Video:** assembled by MoneyPrinterTurbo, then shown on the dashboard for a final check.

You post each video yourself. Nothing is uploaded automatically, because the YouTube and Meta monetization rules penalize unreviewed mass-produced AI content.

Everything is reviewed in a local web dashboard at http://127.0.0.1:8765. It only listens on 127.0.0.1, so only this PC can open it.

Design: `docs/superpowers/specs/2026-10-23-shorts-pipeline-design.md` and `docs/superpowers/specs/2026-10-23-web-dashboard-design.md`

## Setup (Windows, one time)

Requires Python 3.12 and FFmpeg on PATH. Run every command from this folder.

1. **Install the dashboard.**
   ```
   py -3.12 -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   copy .env.example .env
   ```

2. **Install MoneyPrinterTurbo in its own venv.** Pin the version, because CLI flags change between releases.
   ```
   py -3.12 -m venv .mpt-venv
   .mpt-venv\Scripts\pip install mpt==1.3.9
   mkdir mpt_home
   copy .mpt-venv\Lib\site-packages\app\_assets\config.example.toml mpt_home\config.toml
   ```
   In `mpt_home\config.toml`, set:
   - `listen_host = "127.0.0.1"`
   - `subtitle_provider = "whisper"`
   - in the `[whisper]` section: `model_size = "small"`, `device = "cpu"`, `compute_type = "int8"`

3. **Get the free API keys and put them in `.env`.**
   - **Gemini:** create a key at https://aistudio.google.com and set `GEMINI_API_KEY`.
   - **Cloudflare:** create a free account. Copy the Account ID into `CF_ACCOUNT_ID`. Create an API token with the "Workers AI" permission and put it in `CF_API_TOKEN`.

4. **Clone your voice.**
   1. Record 10–15 seconds of clear speech in a quiet room as `voice\me.wav`. Cleaning it first (e.g. with Adobe Podcast Enhance) improves the clone.
   2. Run:
      ```
      .venv\Scripts\pocket-tts export-voice voice\me.wav voice\me.safetensors
      .venv\Scripts\pocket-tts generate --voice voice\me.safetensors --text "Testing my voice."
      ```
   3. Listen to `tts_output.wav`; it should sound like you. If the model download asks for access, accept the terms at https://huggingface.co/kyutai/pocket-tts and run `.venv\Scripts\hf auth login`.

5. **Add music (optional).** Download tracks from the YouTube Audio Library into `mpt_home\storage\bgm\`. Set `BGM_FILE` to one filename, or leave it empty for no music.

6. **Character reference (optional).** Put an image of your recurring character, under 512×512, at `ref.png`. Every scene image will follow it.

7. **Check everything.** Run each of these. Each should print `OK <n> tests`.
   ```
   .venv\Scripts\python test_pipeline.py
   .venv\Scripts\python test_runner.py
   .venv\Scripts\python test_web.py
   ```

## Daily use

- **Start the dashboard:** run `run_web.bat`. It opens http://127.0.0.1:8765 in your browser. Set `DASHBOARD_PORT` in `.env` to use another port.
- **To start it automatically at login,** press Win+R, type `shell:startup`, and put a shortcut to `run_web.bat` in the folder that opens. No admin rights are needed, and unlike a scheduled task it has no 72-hour run limit.
- **Topics:** start one now with the new-topic form on the dashboard, or add them to `topics.txt` (editable on the dashboard too), one per line. Once a day, at or after `DAILY_TIME`, the dashboard takes the next one. If the PC was off at that time, it catches up when the dashboard starts.
- **Review each job on its page.** Click a job in the list:
  - **Script:** edit it if needed, then Approve or Reject.
  - **Scene images:** edit a scene's prompt and press Regenerate to redo it. Then Approve all images or Reject.
  - **Rendering:** the page shows progress. If the render fails, press Retry.
  - **Finished video:** watch it, copy the caption, then Mark posted or Reject.
  - Errors and quota messages show on the job page. A Retry button appears whenever a job is stalled.
- **Before posting,** turn on YouTube "Altered content" and Meta "AI info". Keep the voice credit line in the caption; it's a license requirement.

## Claude Code skill

Ask Claude Code "make scene images for: <topic or script>". The `scene-images` skill (`.claude/skills/scene-images/`) creates a job and generates and reviews the images with you. Then open the job on the dashboard and press Retry to render it.

## Free-tier limits

- **Cloudflare:** 10,000 neurons a day, resetting at 00:00 UTC. That's about 60 images, and each video uses 6–8 plus any redos.
- **Gemini:** limits are per Google project. Check them in AI Studio.
- **If a limit is hit,** the job page says so. Press Retry after the reset, or the job resumes on the next daily run.
