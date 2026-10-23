# Cancel button and clip mode

Approved in chat on 2026-10-24 ("go ahead and proceed to the plan you have").

## Cancel

- A busy job page shows **Cancel**. Pressing it sets a per-job flag (`runner.CANCEL`); the page then says it is stopping.
- The running step stops at its next safe point: every progress line, every image, every Whisper segment,
  and once a second while an external program (MoneyPrinterTurbo, ffmpeg) runs. External programs are killed
  with their whole process tree (`taskkill /T /F`).
- Finished work is kept. Status does not change. The note says "Cancelled…", and the page offers Retry and Reject.
- Startup recovery and the daily run do not restart a cancelled job.
- Reject while busy also cancels the running step.

## Clip mode (official clipping campaigns)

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
