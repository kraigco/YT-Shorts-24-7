# Web Dashboard Design (MVP)

Date: 2026-10-23
Status: Built directly to MVP at the user's request ("proceed until MVP"); this spec records the decisions.

## Goal

Replace the Telegram bot with a local web dashboard for the same pipeline. The user reviews scripts, scene images and finished videos in the browser on this PC.

## Decisions

- **Local only.** The server binds to `127.0.0.1` on `DASHBOARD_PORT` (default `8765`) and opens the browser on start. There is no login because nothing outside the PC can reach it.
- **No new dependencies.** It uses Python's stdlib `http.server` (`ThreadingHTTPServer`) and server-rendered HTML forms that post and then redirect. The only JavaScript is none: busy pages refresh themselves with `<meta http-equiv="refresh">`.
- **Telegram removed.** `bot.py`, `run_bot.bat`, `python-telegram-bot` and the `TELEGRAM_*` settings are deleted. `httpx` becomes an explicit requirement (it was previously pulled in by the bot library).
- **`runner.py`** holds the orchestration that used to live in `bot.py`, with no UI code:
  - `advance`, `regen_scene`, `daily`, the `BUSY` guard (now thread-safe) and `ALLOWED` actions per status.
  - Messages that used to go to Telegram (errors, quota hits) are written to `jobs/<job>/note.txt` and shown on the job page.
- **`web.py`** handles HTTP and HTML only. Every action calls `runner`. Slow steps run in background threads.
- **Daily topic.** A scheduler thread checks every 30 s. It runs once per day at or after `DAILY_TIME` and records the date in `jobs/.last_daily`, so a PC that was off or asleep at that time still gets its daily run when the dashboard starts.

## Pages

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

## Security

- Requests must carry a `Host` of `127.0.0.1:<port>` or `localhost:<port>`. This blocks DNS rebinding.
- A POST with an `Origin` header that isn't the dashboard's own origin is rejected. This blocks other websites from submitting forms to it (cross-site request forgery).
- All dynamic text is HTML-escaped. Gemini output and prompts are untrusted.
- Job names must match `[0-9a-z-]+`. File paths are resolved and must stay inside the job folder.

## Testing

Plain-assert tests in `test_runner.py` and `test_web.py`, alongside the existing `test_pipeline.py`:
- **Runner:** allowed actions, the busy guard, reject during render, regenerate quota note, daily survives a bad job, `pop_topic`, `daily_due`.
- **Web:** run against a real server on an ephemeral port. Covers escaping, a cross-site POST returning 403, a bad `Host` returning 403, path traversal returning 404, and a video Range request returning 206.

## Out of scope

- Access from a phone or any other device.
- Login.
- Push notifications.
- Automatic posting.
