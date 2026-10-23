# YT-Shorts-24-7

Turns a topic into a storytelling Short at $0 running cost, with your approval at every step:

1. **Topic:** taken from `topics.txt` each day.
2. **Script:** written by Gemini. You approve or edit it.
3. **Scene images:** 6–8 per video, from Cloudflare. You approve or redo each one.
4. **Narration:** your cloned voice, made by PocketTTS on the CPU.
5. **Video:** assembled by MoneyPrinterTurbo, then sent to you on Telegram.

You post each video yourself. Nothing is uploaded automatically, because the YouTube and Meta monetization rules penalize unreviewed mass-produced AI content.

Design: `docs/superpowers/specs/2026-10-23-shorts-pipeline-design.md`

## Setup (Windows, one time)

Requires Python 3.12 and FFmpeg on PATH. Run every command from this folder.

1. **Install the bot.**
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
   - **Telegram:** message `@BotFather`, send `/newbot`, and put the token in `TELEGRAM_BOT_TOKEN`. Message `@userinfobot` to get your numeric ID for `TELEGRAM_USER_ID`. Then open your new bot and press **Start**. Telegram doesn't let a bot message you first, so skipping this means the bot can't send you anything.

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

7. **Check everything.** Run `.venv\Scripts\python test_pipeline.py`. It should print `OK 22 tests`.

## Daily use

- **Start the bot:** run `run_bot.bat`.
- **To start it automatically at login,** press Win+R, type `shell:startup`, and put a shortcut to `run_bot.bat` in the folder that opens. No admin rights are needed, and unlike a scheduled task it has no 72-hour run limit.
- **Topics:** add them to `topics.txt`, one per line. Each day at `DAILY_TIME` the bot takes the next one.
- **Telegram commands:**
  - `/new <topic>`: start a video now.
  - `/status`: list open jobs.
  - `/retry <job>`: resume a job after a quota or render error.
- **Before posting,** turn on YouTube "Altered content" and Meta "AI info". Keep the voice credit line in the caption; it's a license requirement.

## Claude Code skill

Ask Claude Code "make scene images for: <topic or script>". The `scene-images` skill (`.claude/skills/scene-images/`) creates a job and generates and reviews the images with you. The bot can then render it.

## Free-tier limits

- **Cloudflare:** 10,000 neurons a day, resetting at 00:00 UTC. That's about 60 images, and each video uses 6–8 plus any redos.
- **Gemini:** limits are per Google project. Check them in AI Studio.
- **If a limit is hit,** the bot says so and the job resumes on the next daily run.
