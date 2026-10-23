# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

One solo creator, the owner of this repo, working at their own Windows PC. They review one or two storytelling Shorts a day in a few minutes each: approve or edit the script, approve or regenerate the scene images, watch the finished video, then post it themselves.

## Product Purpose

Turn a topic into an original, monetization-safe storytelling Short at zero running cost. A human approves every step. Success means a reviewed video ready to post, with the creator spending minutes, not hours, and never shipping unreviewed AI output.

## Positioning

A local, $0 pipeline with human review gates built in (script, scene images, final video). It is designed around YouTube's and Meta's originality rules rather than mass auto-posting: the creator's own cloned voice, original images and original music. Nothing posts automatically.

## Operating Context

- **Dashboard:** local only, at http://127.0.0.1:8765, started with `run_web.vbs`.
- **Daily topic:** taken from `topics.txt` at `DAILY_TIME`.
- **Job states:** drafted, script_ok, images_ok, rendered, done, rejected. Each job lives in `jobs/<date>-<slug>/`.
- **Progress:** long steps show a timestamped activity log. Rendering takes minutes; image generation takes seconds per image.
- **Before posting:** the creator turns on YouTube's "Altered content" setting and Meta's "AI info" label, and keeps the voice credit line.

## Capabilities and Constraints

- **Pages:** server-rendered HTML forms from Python's stdlib `http.server`.
- **No JavaScript:** the CSP blocks scripts and framing.
- **Local only:** the server listens on 127.0.0.1 only.
- **Fonts and assets:** must be served from the project itself. No external hosts.
- **Pages:** a home page (new topic, jobs list, daily topics editor) and a job page per stage (script editor, scene image grid with per-scene prompt and Regenerate, progress log, video player with caption).
- **Must not use:** Pokémon trademarks, names, logos, character sprites or game font files.

## Brand Commitments

- **Visual reference, set by the user (2026-10-24):** a clean, dark creator studio in the channel's colours (deep teal with warm amber, as on the Lantern Tales banner). No game theme; the earlier handheld-RPG look was retired at the user's request.
- **Copy voice:** plain and direct; controls name their action.

## Evidence on Hand

- **Real data:** the creator's own jobs, scripts, scene images and videos under `jobs/`.
- **No testimonials, customers or metrics exist.** None may be invented.

## Product Principles

1. A human approves every gate; the interface makes the current gate and its single next action obvious.
2. Show what the machine is doing right now; never a silent "working".
3. Zero running cost and local-only by design.
4. Never auto-post; posting stays a deliberate human act.
