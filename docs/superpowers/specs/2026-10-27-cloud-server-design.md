# Cloud server: the dashboard and pipeline with the PC off

Date: 2026-10-27. Status: on hold. Oracle's card check failed at sign-up, so a no-card option is being chosen.

## Goal

The dashboard opens from any device (phone included) and keeps making and uploading videos while the PC is off.
Budget stays $0.

## Decisions

- **Host:** an Oracle Cloud Always Free VM. Shape VM.Standard.A1.Flex (ARM), 4 OCPUs, 24 GB RAM. Ubuntu 24.04
  aarch64, 100-200 GB boot volume.
- **Region:** home region Japan Central (Osaka). It is chosen at sign-up and can't be changed. It is less crowded
  for A1 than Singapore or Tokyo. The region doesn't matter to the US audience, since YouTube serves the videos.
- **Account:** upgraded to Pay As You Go right after sign-up, with a $1 budget alert. It still costs $0 inside the
  Always Free limits. The upgrade:
  - exempts the VM from Oracle's idle reclaim (the 95th-percentile CPU, network and memory rule over 7 days);
  - usually gets past "Out of host capacity".
- **Images:** `LOCAL_IMAGES=cloud`; Cloudflare draws every image, since there is no GPU. Its free daily quota caps
  videos per day. We measure the real number in week 1.
- **Same output:**
  - fonts: install `ttf-mscorefonts-installer` for the captions' and thumbnails' Arial Black, plus the repo's Fira
    fonts for the dashboard;
  - ffmpeg from Ubuntu;
  - Python deps from `requirements.txt` (pocket-tts, faster-whisper and PyAV all have aarch64 wheels).
- **Service:** `web.py --no-browser` under a systemd unit with `Restart=always`, as a non-root user. The scheduler
  and `resume_all` run as on the PC.
- **Link:** Tailscale on the VM, with Funnel to `127.0.0.1:8765`. The same password sign-in applies. The VM gets a
  new `*.taile12ba3.ts.net` name, and the PC's Funnel is turned off at cutover.
- **Code:** the VM holds a bare git repo, used as remote `cloud` over SSH via Tailscale. Updates go out with
  `git push cloud main`, then a post-receive hook checks out and restarts the service. GitHub is not involved.
- **Data copied once, PC to VM, over SSH/Tailscale** (never via GitHub):
  - `jobs/`, unposted and archive, about 360 MB;
  - `.env`, `youtube_token.json`, `client_secrets.json`;
  - `niche.txt`, `topics.txt`;
  - the music folder `mpt_home/storage/bgm` with `credits.json`.
- **Phone copy:** `KIT_DIR=off` (no OneDrive). Downloads and Copy buttons on the dashboard replace it.

## Code changes expected (small)

- No Windows-only path runs in cloud mode. Already guarded:
  - `idle_seconds` returns 0 off Windows;
  - `sd-cli.exe` is unused with `LOCAL_IMAGES=cloud`;
  - the Settings page hides PC drawing when sd-cli is missing.
- Startup, systemd unit and deploy hook live in a new `deploy/` folder: `install.sh`, `shorts.service`,
  `post-receive`. `run_web.vbs` and `stop_web.bat` stay for the PC.
- `README.md` gets a "Run it in the cloud" section.

## Cutover

1. **Run in parallel.** The PC keeps running while the VM is set up and checked.
2. **Checks on the VM:**
   1. the test suites pass;
   2. one full video is made start to finish;
   3. a YouTube upload works (private test);
   4. the user opens the new link on the phone with the PC off.
3. **Switch over.** Stop the PC dashboard and its Funnel, so two schedulers never make the same videos. Remove the
   PC's Startup shortcut, or keep it disabled.

## Risks

- A1 capacity may be unavailable for a while. Mitigation: the upgrade, then retry later.
- The Cloudflare quota limits videos per day. Possible later add-on: the PC, when on, draws images for the VM.
- The VM disk is the only copy of `jobs/` once the PC stops. Posted videos are on YouTube anyway, and the archive
  is deleted after 30 days.
