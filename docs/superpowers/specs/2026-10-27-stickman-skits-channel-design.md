# Roommate Wars: stickman prank skits as a second channel on the same dashboard

Date: 2026-10-27. Status: draft, for the user's review.

## Goal

A second YouTube channel, **Roommate Wars**, of funny animated prank skits made **Shorts first**. The look is the
round-head stickman of Day One Films' "DISCIPLINE" (2:38, 5.2M views in its first month). It runs on the same dashboard as
Lantern Tales: a switch at the top picks the channel. Retention is the goal: the first 3 seconds must hook. Budget stays
$0. Videos are uploaded only with the Upload to YouTube button, as now.

## What the user decided

- **Format:** Shorts first. Each video is a vertical Short of 30 to 60 s with one prank. A weekly 3-minute compilation
  of 4 to 5 Shorts, for long-video watch hours, may come later; it is out of scope for now.
- **Voices:** characters talking. Each character has its own voice; there is no narrator.
- **Animation:** our code draws the stickmen and AI draws only the backgrounds.
- **Cast:** a fixed cast, like a show.
- **Dashboard:** one app with a channel switch. Each video is tagged with its channel.
- **Voice engine:** Claude chooses new free voices that suit the characters.
- **Ending:** a big reveal near the end, as the viewer's reward for staying. Then an in-character subscribe line, then a
  hard cut back to the opening line, so the Short replays.
- **Content rules for every channel** (the user's, relayed by the other session):
  - hook in the first 3 s;
  - keep viewers curious about what is being talked about;
  - the video shows and delivers exactly what is talked about;
  - end with a subscribe ask, or a line that makes interested viewers subscribe;
  - end on a big reveal that rewards viewers for staying (the user's, asked directly).

## One Short

- **Shape:** 1080x1920, 24 fps, 30 to 60 s.
- **Script:** Gemini writes it as JSON:
  - title, description and tags;
  - 1 or 2 locations;
  - 8 to 16 lines.
- **Each line** gives the speaker, the words, a face, an action, and optionally a sound effect:
  - faces: neutral, angry, shocked, laughing, smug, scared;
  - actions: none, walk_in, walk_out, point, facepalm, shrug, hands_up, jump, fall, shake.
- **Every action needs a fallback:** an unknown face or action plays as neutral or none, never as an error.
- **Cold open** (the first 3 s):
  - the first line at 0.0 s is mid-prank or the payoff, never set-up, for example "Ben. Why is the fridge SCREAMING?";
  - the speaker is in close-up with a strong face (shocked or angry);
  - a big caption is on screen from frame 1;
  - a sound effect hits at 0 s;
  - there is no intro, title card or silence.
- **Choosing the opening:** Gemini writes 3 candidate opening lines and keeps the strongest.
- **The rest of the Short:**
  - **Curiosity:** the opening raises a question that the Short answers on screen: we see the prank happen, matching
    exactly what was talked about.
  - **Pattern interrupt every 2 to 3 s:** a cut, a face change or an action.
- **Story shape:**
  1. the cold open, which teases the reveal without giving it away;
  2. how it happened;
  3. the escalation;
  4. **the big reveal**;
  5. the subscribe line;
  6. the cut back to the opening.
- **The big reveal** lands in the last quarter, as the reward for staying:
  - what it can be: the twist the opening promised, such as who really pranked whom, the prank's full result shown at
    last, or a prank back;
  - the script marks it `"reveal": true` on one line;
  - it gets the strongest treatment of the Short: a snap zoom on the reaction, a sound sting, a half-second freeze, and
    the biggest caption.
- **Ending:** right after the reveal, an in-character subscribe line ("Subscribe, or Jake pranks YOU next"), then a hard
  cut back to the opening line.
- **Viral checks** flag a script that breaks the rules. Each check offers Rework, like the Shorts checks:
  - a first line over 10 words, or a neutral first face;
  - no reveal, a reveal before the last quarter, or an opening that already says what the reveal is;
  - no subscribe line;
  - a gap of more than 3 s with no cut, face change or action;
  - a length outside 30 to 60 s.
- **Pranks:** harmless and relatable (roommates, office, school, siblings):
  - nothing dangerous, cruel or humiliating;
  - nothing that makes someone believe they are in real danger.

  Two reasons: YouTube's harmful-pranks policy, and advertisers.
- **Audience:** every Short is uploaded as "not made for kids". The humor targets teens and adults; the cartoon look
  must not read as a kids' channel.
- **Captions:** burned in, big, one line at a time, in the speaker's color. Each line's audio is made separately, so its
  start and end are known exactly and Whisper is not needed.
- **Thumbnail:** drawn by our code. One character's face, big and exaggerated, on the location background, with 2 to 4
  big words.

## Animation

- **Stickmen are drawn in code** with pycairo, which gives smooth (anti-aliased) lines. It is a new dependency, free and
  LGPL/MPL licensed. Each character is defined by:
  - a head: a round, pale face with simple eyes, brows and mouth;
  - one accessory: cap, glasses, ponytail or mustache;
  - a color for the accessory and caption;
  - a voice.
- **Faces** are made from brow, eye and mouth shapes. The characters blink at random.
- **The talking mouth** follows the loudness of the speaker's audio, frame by frame, with 3 mouth shapes.
- **Body:** 2D stick limbs with poses for each action. Walking is a leg-swing cycle while the character moves across.
  `fall`, `jump` and `shake` are short animated moves.
- **Backgrounds:** AI draws one per location, vertical, the same way scene images are made now (Cloudflare or this PC).
  They use a flat, simple, muted style so the stickmen stand out. That is 1 or 2 images a Short, well inside the free
  daily limit.
- **Camera:** close-ups of the speaker by default, which suit a vertical frame. A two-shot is used when the prank needs
  both characters in view. The shots are planned from the script.
- **Sound:**
  - each line's voice;
  - sound effects from CC0 packs (for example Kenney's impact and interface packs), credited in `sfx/credits.json` even
    though CC0 needs no credit;
  - a light comedy music bed: a new "comedy" mood in tools/music.py, under the voices;
  - the final mix leveled to -14 LUFS, like the Shorts (pipeline.LOUDNESS).

## Voices

- **This PC** (GTX 1050 Ti with 4 GB, i5-4570, 16 GB RAM) rules out the big dialogue models such as Dia and Orpheus.
- **Candidates,** tested in build step 1:
  - Kokoro-82M (Apache 2.0): fast on a CPU, clear, and many American voices;
  - Chatterbox (MIT): has an emotion-exaggeration setting that suits comedy, but is slower;
  - CosyVoice2-0.5B, from the user's VoiceStudio suggestion:
    - it takes emotion instructions and inline laughter tags;
    - its weights are tagged Apache 2.0, but the model page says "for academic purposes only";
    - so it is used only if it clearly beats the other two, and only after that wording is checked;
  - Pocket TTS, as now: the fallback.
- **Ruled out:** OmniVoice, VoiceStudio's default engine. Its weights are CC-BY-NC (non-commercial), so a monetized
  channel can't use them. VoiceStudio itself is an AGPL desktop app; the pipeline would call the chosen model from Python
  directly instead.
- **How the engine is picked:**
  - the user listens to the test scene;
  - the engine must make a 60-second Short's voices in 5 minutes or less on this PC;
  - before it is used, its license is checked on the model's own page.
- **The engine is behind one function,** `speak(text, voice, face) -> wav`, so it can be swapped later.

## Starting cast

All four are editable in `channels/skits/cast.json`. Voices are given once the engine is picked.

| Name | Role | Look |
|---|---|---|
| Jake | the prankster | red cap |
| Ben | his roommate, who always falls for it | glasses |
| Mia | the smart one, who pranks back | ponytail |
| Mr. Grumble | the landlord | mustache |

## Channel switch

- **Channel list:** `channels.py` defines two channels:
  - `lantern`: the current files and settings, unchanged. Its kind is shorts.
  - `skits`: under `channels/skits/` it has `topics.txt`, `niche.txt`, `cast.json` and `youtube_token.json`. Its kind
    is skit.
- **Tagging:** each job folder gets `channel.txt`. A job without one is `lantern`, so every existing job keeps working.
- **The switch:** it sits in the dashboard header and sets a `channel` cookie, so each device keeps its own choice. The
  home page, Up next, New story, the niche and Analytics all follow the selected channel.
- **Jobs:** they keep their status flow and resume as now. `runner.advance` runs skit steps for skit jobs:
  1. script;
  2. backgrounds, made while the voices are made;
  3. animation and render;
  4. finished.
- **Upload:** it uses the job's channel token. A skit uploads as a Short: vertical, category Comedy, not made for kids,
  with a code-drawn thumbnail.
- **The Sunday GitHub batch** stays Lantern-only. Skits are made on this PC.
- **Links to the Shorts story formats** (from the other session's formats work):
  - Skit jobs skip the format pick. Today `runner.advance` calls `analytics.pick_format(analytics.videos())` and writes
    `format.txt`.
  - Skit captions get no "Format: <label>" line. `analytics._parse` reads that line from the feed, and a missing line
    counts as "facts".
  - Analytics needs a channel id for each channel: `YOUTUBE_CHANNEL_ID` for Lantern Tales and a new
    `SKITS_CHANNEL_ID`. Today `analytics.configured_channel()` reads only the first. The views log `jobs/.views.jsonl` is
    keyed by video id, so the two channels can share it. `.suggestions.json` is shared too, so it gets one file per
    channel.

## Files

| File | Holds |
|---|---|
| `channels.py` (new) | the channels, `job_channel(job)`, and per-channel paths |
| `skit.py` (new) | the script prompt and checks, the cast, voices per line, the line timeline, the shot plan and the viral checks |
| `stickman.py` (new) | drawing a character in a pose with a face and mouth, frame rendering, and the thumbnail |
| `pipeline.py`, `runner.py`, `web.py`, `uploader.py`, `analytics.py` | the switch, per-channel paths, skit steps in advance, the upload settings, the channel id for each channel |
| `test_skit.py`, `test_stickman.py`, `test_channels.py` (new) | plain-assert tests, like the others |

The existing files are shared with another Claude session working on this repo. Changes to them wait until the two
sessions agree who edits what. The new files can be written at any time.

## Build order

1. **Test scene, which the user approves.** A 15 to 20 s cold open with two characters and one location, made with each
   voice candidate. The user picks the voice and judges the look and the hook.
2. **Skit pipeline:** from a command line, a topic becomes a finished Short.
3. **Channel switch and dashboard.**
4. **Upload settings and thumbnail.** Then the first real Short, uploaded by the user.

## Testing

- **Unit tests:**
  - the script JSON is validated, and an unknown face or action falls back;
  - each viral check fires on a script made to break it, including a missing, early or spoiled reveal;
  - the line timeline adds up to the audio length;
  - the mouth opens when the audio is loud;
  - a drawn character is pixel-identical on two renders;
  - jobs default to `lantern`;
  - the cookie switches the home page;
  - the upload picks the right token and settings.
- **A real render** of the test scene, checked by eye: screenshots plus the user's review.

## Risks

- **Flat comedy voices.** Mitigation: the test scene comes first, and the engine can be swapped.
- **Old CPU render time.** About 1,400 frames are drawn and encoded per Short, expected to take under 2 minutes. It is
  measured in step 1.
- **Mass-produced look.** YouTube's "inauthentic content" policy targets templated, repetitive uploads. Mitigation:
  - the fixed cast, written jokes and the user's review of each Short;
  - a steady posting pace, not floods.
- **Monetization bar.** The same as Lantern Tales: 1,000 subscribers and 10M Shorts views in 90 days. A later weekly
  compilation can add long-video watch hours.

## Out of scope for now

- The weekly 3-minute compilation.
- Lip-synced phonemes: the mouth follows loudness only.
- Props as separate moving objects: they are drawn into the background or shown as code-drawn effects.
- Skits in the GitHub weekly batch.
- Analytics comparing the two channels.
