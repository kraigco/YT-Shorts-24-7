# YT-Shorts-24-7

Turns a topic into a storytelling Short at $0 running cost, with your approval at every step:

1. **Topic:** typed into the dashboard or started from `topics.txt`; every Sunday GitHub also makes 7 on its own (Weekly batch on GitHub).
2. **Script:** written by Gemini. You approve or edit it.
3. **Scene images:** 6–8 per video, from Cloudflare. You approve or redo each one.
4. **Narration:** your cloned voice, made by PocketTTS on the CPU.
5. **Video:** slow-zoom clips, voice, music and word-by-word captions put together with FFmpeg in about a minute, then shown on the dashboard for a final check.

You post each video yourself. Nothing is uploaded automatically, because the YouTube and Meta monetization rules penalize unreviewed mass-produced AI content.

Everything is reviewed in a local web dashboard at http://127.0.0.1:8765. It only listens on 127.0.0.1, so only this PC can open it.

Design records: `docs/design-history.md`. The dashboard's look: `DESIGN.md`.

## Setup (Windows, one time)

Requires Python 3.12 and FFmpeg on PATH. Run every command from this folder.

1. **Install the dashboard.**
   ```
   py -3.12 -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   copy .env.example .env
   ```

2. **Get the free API keys and put them in `.env`.**
   - **Gemini:** create a key at https://aistudio.google.com and set `GEMINI_API_KEY`.
   - **Cloudflare:** create a free account. Copy the Account ID into `CF_ACCOUNT_ID`. Create an API token with the "Workers AI" permission and put it in `CF_API_TOKEN`.

3. **Pick the narrator.** `VOICE_FILE=bill_boerst` uses a built-in Pocket TTS voice: a LibriVox audiobook narrator, CC0, so it is free to monetize. Other commercial-safe built-ins: `michael`, `mary`, `jane`, `eve` (American, VCTK, CC-BY 4.0) and `marius`, `javert` (CC0). Avoid `cosette` and `jean`: their licenses are non-commercial. To narrate in your own voice instead, record 10–15 s as `voice\me.wav`, run `.venv\Scripts\pocket-tts export-voice voice\me.wav voice\me.safetensors` and set `VOICE_FILE=voice\me.safetensors`.

4. **Make the music.** Run `.venv\Scripts\python.exe tools\music.py` once. It composes original tracks for each mood (eerie, mystery, tense, sad, wonder) into `mpt_home\storage\bgm\`, so Content ID can never claim them, and each video gets one that fits its mood. Licensed tracks can sit beside them: horror storytelling uses Kevin MacLeod's CC BY 4.0 tracks from incompetech.com (cut to 90 s and loudness-matched to -17 LUFS, named `<mood>_km-<title>.mp3`), and `storage\bgm\credits.json` maps each such file to its credit line, which the post caption then adds automatically. Never put a downloaded song (TikTok trends included) into that folder: it gets claimed. To ride a trending sound, add it in the YouTube or TikTok app when you post (Add sound), where it is licensed; empty the folder first if you want only that sound.

5. **Character reference (optional).** Put an image of your recurring character, under 512×512, at `ref.png`. Every scene image will follow it.

7. **Check everything.** Run each of these. Each should print `OK <n> tests`.
   ```
   .venv\Scripts\python test_pipeline.py
   .venv\Scripts\python test_runner.py
   .venv\Scripts\python test_web.py
   .venv\Scripts\python test_clips.py
   .venv\Scripts\python test_music.py
   ```

8. **Open it from anywhere (optional).** The PC stays the server; Tailscale Funnel gives it a public HTTPS link and the dashboard asks for a password.
   1. Install Tailscale from tailscale.com/download and sign in.
   2. In a terminal run `tailscale funnel --bg 8765`. The first time, it prints a link to turn on HTTPS and Funnel for your account: open it, approve, and run the command again. It prints your address, like `https://my-pc.tail1234.ts.net`.
   3. In `.env`, set `PUBLIC_HOST` to that address and `DASHBOARD_PASSWORD` to a password of 12 or more characters, then restart the dashboard. It refuses to start with a public link and no password.

   Every device, this PC included, then signs in once; a dashboard restart signs everyone out. Wrong passwords cost a second each. Change the password any time under Settings (top right); that signs every other device out. On a shared computer, use a private window. To turn the link off: `tailscale funnel reset`.

9. **Upload to YouTube from the dashboard (optional).** Once connected, a finished video's page has an Upload to YouTube button (any device). It uploads the video with its title, description and hashtags, marks it as altered/synthetic content, sets the thumbnail (needs a phone-verified channel), saves the link, and counts the job as posted. It never uploads by itself.
   1. At https://console.cloud.google.com create a project and enable **YouTube Data API v3**.
   2. **OAuth consent screen:** External; add your channel's Google account as a test user, then press **Publish app** (in Testing, the sign-in expires every 7 days).
   3. **Credentials → Create credentials → OAuth client ID → Desktop app.** Download the JSON and save it in the repo as `client_secrets.json`.
   4. On this PC run `.venv\Scripts\python uploader.py`, sign in with the channel's account and allow it. It saves `youtube_token.json` (both files are git-ignored).

   Until Google audits the project (free: https://support.google.com/youtube/contact/yt_api_form), YouTube keeps every API upload **private**. Apply for the audit right away; until it passes, post from the YouTube app with Download video instead. Each upload uses about 100 of the API's 10,000 free units a day.

## Images on this PC (optional)

With an NVIDIA graphics card (4 GB is enough), scene images can be drawn on this PC with the same FLUX.2 klein 4B model Cloudflare uses, so the look matches, with no daily limit. It takes about 90 seconds an image, against a few seconds on Cloudflare. Pick who draws on the dashboard's **Settings** page (saved as `LOCAL_IMAGES` in `.env`; the next image uses it, no restart):
- **Both** (`both`), fastest: the PC and Cloudflare draw a video's scenes together (the PC one at a time, Cloudflare four at once); once Cloudflare's daily limit is used up, the PC draws the rest and Cloudflare isn't asked again until it resets.
- **Auto** (`auto`): the PC draws while you're at it (keyboard or mouse used in the last 10 minutes); while you're away Cloudflare draws, and the PC takes over once Cloudflare's daily limit is used up.
- **This PC** (`pc`): always the PC.
- **Cloudflare** (`cloud`, or empty): Cloudflare only; at its daily limit the job waits for the next day.

Setup, into `tools\local_image\` (git-ignored, about 6 GB):
- `bin\`: the [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp/releases) Windows release built for CUDA 12 (CUDA 13 builds dropped older cards such as the GTX 10 series), with its CUDA runtime DLLs.
- `models\flux-2-klein-4b-Q4_0.gguf` from `leejet/FLUX.2-klein-4B-GGUF`, `models\Qwen3-4B-Q4_K_M.gguf` from `Qwen/Qwen3-4B-GGUF`, and `models\flux2-klein-vae.safetensors` (the `vae/` file of `black-forest-labs/FLUX.2-klein-4B`). All Apache-2.0.

## Daily use

- **Start the dashboard:** double-click `run_web.vbs`. It runs with no console window and opens http://127.0.0.1:8765 in your browser; double-click it again any time to reopen the page. Output and errors go to `dashboard.log`. Set `DASHBOARD_PORT` in `.env` to use another port.
- **Stop it:** double-click `stop_web.bat`. A running step stops too and resumes on the next start. (To watch the output in a console window instead of `dashboard.log`, run `wscript run_web.vbs console`.)
- **To start it automatically at login,** press Win+R, type `shell:startup`, and put a shortcut there to `wscript.exe "<repo>\run_web.vbs" startup` (the `startup` argument skips opening a browser tab). No admin rights are needed, and unlike a scheduled task it has no 72-hour run limit.
- **Your videos with the PC off:** each finished video's kit (video, thumbnail and `post.txt` with the title, description and posting settings) is copied to `OneDrive\Shorts Studio\<job>`, so the OneDrive app on your phone has it even when this PC is off. Edits to the title, caption or thumbnail refresh the copy. Set `KIT_DIR` in `.env` to use another synced folder, or `off`. OneDrive's free 5 GB holds about 150 videos; delete posted ones there.
- **Topics:** start one now with the new-topic form on the dashboard, or add them to `topics.txt` (editable on the dashboard too), one per line. Start now makes the first one. Once a day, at or after `DAILY_TIME`, the dashboard finishes jobs a limit stopped and deletes archived videos past 30 days; the week's 7 are made on GitHub instead (next section).
- **Channel niche:** set it once under Up next (saved in `niche.txt`); Suggest and Find best only pick stories in it. Leave it empty for the default: true mysteries, legends and strange stories from history.
- **Review each job on its page.** The home page is a board: **Your turn** (needs you), **Working** (running by itself) and **Done**. Click a card:
  - **A story runs by itself to the finished video:** script, scenes, images, voice and render, with no approvals on the way. The page shows progress; if a step fails, press Retry.
  - **Cancel:** any running step can be stopped with Cancel. It stops at the next safe point and keeps finished work; press Retry to continue or Reject. A cancelled job is never restarted by itself.
  - **Finished video: one review with a revise control per part.** Edit the title, caption and hashtags (Save text). Change the script and press Remake from this script to make everything again. Change the music, or redo any scene image with a new prompt, then press Re-render video once for all those changes. Then Mark posted or Reject.
  - **Download:** Download video saves the MP4; Download all saves a zip with the video, images, script and a post.txt holding the title and caption.
  - Errors and quota messages show on the job page. A Retry button appears whenever a job is stalled.
- **Before posting,** turn on YouTube "Altered content" and Meta "AI info". Keep the voice credit line in the caption; it's a license requirement.
- **Audience:** scripts, titles, captions and topic suggestions are written for viewers in the United States, Canada, the UK and Australia (American English, US units, about half the stories set in the US); change `AUDIENCE` in `pipeline.py` to retarget. Schedule uploads for US afternoon or evening (roughly 12–9 PM Eastern), then check YouTube Studio → Analytics → Audience → top geographies and "when your viewers are on YouTube" after a few weeks and adjust.

## Weekly batch on GitHub

Every Sunday at 00:30 UTC (08:30 in the Philippines) GitHub makes 7 Shorts on its own machines, with this PC off: Gemini picks fresh stories in the niche, Cloudflare draws the images, and `batch.py` does the rest. They land on the repo's **Releases** page as `week-YYYY-MM-DD` (open it in the GitHub app on your phone): each Short's `.mp4`, its `-thumbnail.jpg` and a `.txt` with the title and description to paste. To make a batch now, or again after a failed one: **Actions → Weekly batch → Run workflow**. The workflow is `.github/workflows/weekly.yml`; it needs the secrets `GEMINI_API_KEY`, `CF_ACCOUNT_ID` and `CF_API_TOKEN`, the variable `NICHE`, and the background music as `bgm.zip` on a release tagged `assets`. A private repo gets 2,000 free Actions minutes a month; a batch takes about 40.

## Clip mode (clipping campaigns)

For official clipping campaigns (e.g. Whop Content Rewards) that give you their footage and pay per view. Use only footage a campaign gave you, and post clips on separate accounts from your storytelling channel.

1. Put the campaign's video file in the `inbox` folder (the dashboard shows its path).
2. On the dashboard, under **New clips**, pick the video and a layout: whole frame on a blurred background, or fill the screen (crops the sides). Optionally paste the campaign's rules and text to add to every caption (e.g. `#ad @creator`). The file moves into the job folder.
3. The dashboard transcribes it with Whisper on the CPU, Gemini picks up to 5 moments of 20–60 s, and ffmpeg cuts 1080×1920 clips with burned-in captions.
4. Watch each clip. Drop the weak ones, or press Pick again for new moments. Then post them yourself, turn on the platform's paid-promotion label, submit the links to the campaign, and press Mark posted.

## Claude Code skill

Ask Claude Code "make scene images for: <topic or script>". The `scene-images` skill (`.claude/skills/scene-images/`) creates a job and generates and reviews the images with you. Then open the job on the dashboard and press Retry to render it.

## Free-tier limits

- **Cloudflare:** 10,000 neurons a day, resetting at 00:00 UTC. That's about 60 images, and each video uses 6–8 plus any redos. The Sunday batch on GitHub uses about 45 of them as soon as the quota resets, so the PC's images that day come mostly from its own graphics card.
- **Gemini:** limits are per Google project. Check them in AI Studio.
- **If a limit is hit,** the job page says so. Press Retry after the reset, or the job resumes on the next daily run.
