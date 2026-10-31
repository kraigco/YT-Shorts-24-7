# Long-form Episodes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each channel can run seasons of 8-10 minute, 16:9 episodes ("Survive the Mothman" for Lantern Tales,
"Prank War" for Roommate Wars). Each episode yields 2-3 Shorts, and every existing Shorts flow is left exactly
as it is.

**Architecture:**
- A season file (`series.py`) holds the arc and the story so far.
- Gemini writes each episode as chapters of skit-format lines (`episode.py`).
- The existing skit renderer draws them at 1920x1080 in a child process with `SKIT_PROFILE=landscape`, so the
  vertical Shorts renderer in the dashboard process never changes.
- HyperFrames adds the DAY cards, subtitles and end screen (`episode_motion.py`, `episode_video.py`).
- `runner.py` runs the steps; `episode_shorts.py` turns the best moments into vertical skit-format Short jobs.
- `uploader.py` posts the episode with chapters and adds it to the season's playlist.
- `web.py` shows a Series panel.

**Tech Stack:**
- Python 3.12 (`.venv`), pycairo, numpy and ffmpeg.
- Gemini free tier (`pipeline.gemini`), and Cloudflare free tier then the local GPU (`pipeline.draw`).
- Chatterbox and Pocket voices (`voices.speak`), HyperFrames 0.8.216 (`motion.py`), and YouTube Data API v3.

**Spec:** `docs/superpowers/specs/2026-10-31-long-form-episodes-design.md`

## Global Constraints

- $0 cost: only `pipeline.gemini`, `pipeline.draw`, local voices, HyperFrames and free API quota. No new paid
  service or package.
- Uploads only from the dashboard's Upload to YouTube button. Nothing posts by itself.
- Every Shorts flow stays as it is:
  - Up next, Suggest, Find best, Start now and Start all;
  - the weekly GitHub batch;
  - the vertical skit and Lantern renders, which must produce the same output as before. The existing
    suites prove that.
- Episode length: 480-600 s of speech (8-10 min). Frame size: 1920x1080 at 24 fps. Episode AI images:
  1344x768.
- Seasons: 6-8 episodes. Chapters: 4-6 of about 90 s. Hook: within 10 s.
- YouTube chapters: the first is at 00:00, there are at least 3, and each lasts at least 10 s.
- Titles: episodes have no `#shorts`, at most 100 characters, and open with two strong keywords. Shorts made
  from episodes follow `pipeline.titled` (`#shorts #viralshorts` plus 2 keywords).
- Advertiser-friendly: `pipeline.AD_RISK` words fail a check. Lantern facts come only from the season's
  Wikipedia article.
- Never write in the real `jobs/` folder from a test; tests use temporary folders as the existing suites do.
  Never restart the dashboard while a job is in `drafted`, `script_ok`, `images_ok` or `clipping`.
- Other Claude sessions edit this working tree. Commit only your own hunks:
  `git add <your files> && git commit -m "..." -- <your files>`. If a file you touched also holds someone
  else's uncommitted hunks, commit through a private index: `GIT_INDEX_FILE=.git/index-tmp`, then
  `git read-tree HEAD`, then a blob of HEAD plus your hunks, then `commit-tree`, then `update-ref`.
- Tests are plain scripts: `"C:/Users/Gaming PC/Documents/GitHub/YT-Shorts-24-7/.venv/Scripts/python.exe" test_x.py`
  prints `OK N tests`. Every task ends with all `test_*.py` green.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Gemini returns a broken episode** (no chapters, an unknown speaker, empty lines, too short):
   `parse_episode` raises ValueError and `write_episode` retries once. The job then shows the reason, and the
   dashboard is never left stuck in `drafted`. (Test in Task 4.)
2. **Make next episode on a finished season, or twice quickly:** the route refuses with 409 and no second job
   is made. A finished season shows New season instead. (Test in Task 11.)
3. **A Lantern premise names a legend with no Wikipedia article:** `propose` drops it, and `create` raises
   instead of writing a season with no facts. (Test in Task 3.)
4. **Cancel, or a dashboard restart, mid-episode-render:** the child render process is killed, half-made files
   are removed, and Retry resumes from the kept voices and images. (Test in Task 7.)
5. **The video uploads but adding it to the playlist fails** (quota, network): the video link is kept, no
   second upload happens, and the next press only retries the playlist add. (Test in Task 10.)

---

### Task 1: Images in any size

**Files:**
- Modify: `pipeline.py` (`cf_image`, `local_image` and `draw`, around lines 914-1010)
- Test: `test_pipeline.py`

**Interfaces:**
- Produces:
  - `pipeline.WIDE = (1344, 768)`;
  - `pipeline.draw(prompt: str, ref: Path | None, size: tuple[int, int] = (IMAGE_W, IMAGE_H)) -> bytes`;
  - `cf_image(prompt, ref, size=(IMAGE_W, IMAGE_H))`;
  - `local_image(prompt, size=(IMAGE_W, IMAGE_H))`.
  - Every existing call keeps its portrait default.

- [ ] **Step 1: Write the failing test** `test_draw_passes_its_size`. Stub `httpx.post` (as the existing
  Cloudflare tests do) and `pipeline.run_cmd` (for `local_image`). Assert that:
  - `draw("x", None, size=WIDE)` sends `"width": (None, "1344")` and `"height": (None, "768")` to Cloudflare;
  - the local path passes `-W 1344 -H 768`;
  - `draw("x", None)` still sends `720` and `1280`.
- [ ] **Step 2: Run** `test_pipeline.py`. Expected: FAIL, because `draw` doesn't accept `size`.
- [ ] **Step 3: Implement** the `size` parameter through `draw` into `cf_image` and `local_image`, and add
  `WIDE`.
- [ ] **Step 4: Run** every suite. Expected: all OK.
- [ ] **Step 5: Commit** `feat: images can be drawn wide, for episodes`.

### Task 2: The Lantern hero, drawn in code

**Files:**
- Modify: `stickman.py` (`ACCESSORIES`, `Character` and `_head`/`draw_character`)
- Test: `test_stickman.py`

**Interfaces:**
- Produces:
  - `stickman.ACCESSORIES` gains `"beanie"` (a knit cap on the head);
  - `Character` gains `holds: str = ""`; `"lantern"` draws a small lit lantern hanging from the back hand at
    every action.
  - The existing cast is unchanged, because `holds` defaults to `""`.

- [ ] **Step 1: Write the failing test** `test_lantern_hero`. Draw
  `Character("You", "beanie", (0.36, 0.42, 0.5), holds="lantern")` with `snapshot` for faces `neutral` and
  `scared`, and actions `none`, `walk_in`, `sneak`, `point` and `hands_up`. Assert that:
  - ink appears above the plain head's top (the beanie);
  - warm lantern pixels (R>200, G>140, B<120) appear within 0.2 H of the back hand, in every action;
  - the same character without `holds` has no such pixels;
  - `snapshot` of an existing cast member is byte-identical to before (compare against a hash taken in the
    test from the unchanged code path with `holds=""`).
- [ ] **Step 2: Run** `test_stickman.py`. Expected: FAIL.
- [ ] **Step 3: Implement** the beanie, and the lantern at the back hand's end point from `_angles`. Add both to
  the `python stickman.py` contact sheet.
- [ ] **Step 4: Run** every suite. Expected: OK. Also run `python stickman.py out/hero.png` and look at it: the
  hero reads as the same person in every pose.
- [ ] **Step 5: Commit** `feat: the Lantern hero, a stickman in a beanie with a lantern`.

### Task 3: Seasons

**Files:**
- Create: `series.py`
- Test: `test_series.py`

**Interfaces:**
- Consumes:
  - `pipeline.gemini`, `pipeline.wikipedia_titles`, `pipeline.trending_searches`, `pipeline.asked_block`;
  - `channels.get`, `skit.load_cast`;
  - `stickman.Character` (Task 2).
- Produces:
  - `HERO = Character("You", "beanie", (0.36, 0.42, 0.5), holds="lantern")`;
  - `seasons_dir(key: str) -> Path`, which is `channels.get(key).folder / "seasons"`;
  - `load(folder: Path) -> dict` and `save(folder: Path, data: dict) -> None`, both on `folder / "season.json"`;
  - `parse_season(raw: str, kind: str) -> dict`, which validates and raises ValueError;
  - `current(key: str) -> Path | None`: the newest season with
    `len(data["episodes"]) < data["episodes_planned"]`;
  - `propose(key: str, n: int = 3) -> list[dict]`, each `{"title", "premise", "source"}`, where `source` is
    `""` for skits;
  - `create(key: str, pick: dict) -> Path`, the new season folder named `slugify(title)`;
  - `record(folder: Path, n: int, job: Path, day_range: str, summary: str) -> None`;
  - `cast(key: str) -> dict`:
    - Lantern: `{"You": Member((HERO, os.environ["VOICE_FILE"]))}`, using `skit.Member`;
    - skits: `skit.load_cast(channels.get("skits").folder / "cast.json")`.
  - `season_of(job: Path) -> tuple[Path, dict]`, from `job / "episode.json"` (`{"season": slug, "n": int}`).
- Season fields:
  - `title`, `premise`, `episodes_planned` (6-8), `hero` (cast names), `creature` (Lantern),
    `source` (Lantern);
  - `locations` (`{name: prompt}`);
  - `arc` (one line per planned episode);
  - `episodes` (`[{n, job, day_range, summary}]`);
  - `playlist_id` (`""`).

- [ ] **Step 1: Write the failing tests:**
  - `test_parse_season`: a valid reply parses. A reply with `episodes_planned` 9, an empty `arc`, a `hero`
    outside `cast(key)`, or a Lantern reply with no `creature` or `source` each raise ValueError.
  - `test_current_and_record`, on a temporary seasons folder:
    - a 6-episode season with 6 entries in `episodes` is not current, and with 5 it is;
    - `record` appends `{n, job, day_range, summary}` and survives a reload.
  - `test_propose_drops_unsourced_legends` (Review Focus 3): a stubbed Gemini returns three Lantern premises,
    one naming "Made Up Legend". With `wikipedia_titles` stubbed to know only the other two, `propose` returns
    those two, and `create` with the made-up one raises ValueError.
  - `test_propose_prompt_uses_signals`: the prompt contains the niche, `trending_searches()` items and
    `asked_block` text (all stubbed).
- [ ] **Step 2: Run** `test_series.py`. Expected: FAIL, because there is no module.
- [ ] **Step 3: Implement** `series.py`. Prompts follow `pipeline.TOPICS_PROMPT`'s style:
  - Lantern premises are "Survive the <legend>" arcs set where and when the legend happened, told to "you".
    Each must name an English Wikipedia article.
  - Skits premises are "Prank War" arcs with escalation, payback and alliances.
  - Both are advertiser-friendly, with the `TOPICS_PROMPT` bans.
  - `create` asks for the full season JSON, retries once on ValueError, and saves it.
- [ ] **Step 4: Run** every suite. Expected: OK.
- [ ] **Step 5: Commit** `feat: seasons: a story arc per channel, its hero and the story so far`.

### Task 4: Episode script and checks

**Files:**
- Create: `episode.py`
- Test: `test_episode.py`

**Interfaces:**
- Consumes:
  - `series.load` and `series.cast` (Task 3);
  - `skit.FACES`, `TONES`, `ACTIONS`, `SFX`, `estimate_seconds`, `_tidy`, `parse_skit`'s line rules;
  - `pipeline.gemini`, `AD_RISK`, `fact_check`, `HOOKS`.
- Produces:
  - `MIN_S, MAX_S, HOOK_S = 480, 600, 10`;
  - `parse_episode(raw: str, kind: str, cast: dict) -> dict`, returning:
    - `title`, `description`, `tags`, `thumb`, `summary`, `day_range` (e.g. `"Day 9-11"`);
    - `locations`, `props`;
    - `chapters`: `[{"day": "DAY 9", "title": str}]`;
    - `lines`: a flat list of skit-format lines (`who, say, face, tone, do, sfx, where, show, reveal`) plus
      `chapter: int` (0 is the cold open, 1..k the chapters, k+1 the closing) and `narrated: bool` (True on
      every Lantern line).
  - `write_episode(season: dict, n: int, cast: dict, kind: str) -> dict` and
    `rework_episode(ep: dict, season: dict, n: int, cast: dict, kind: str, failed: list[str]) -> dict`.
    Both retry once on ValueError.
  - `episode_checks(ep: dict, season: dict, n: int, seconds: list[float] | None = None)
    -> list[tuple[bool, str]]`, which checks, in order:
    1. hook: the first line has a shocked, scared or angry face, `do` other than `none`, and starts within
       `HOOK_S`;
    2. cliffhangers: every chapter's last line ends in `?` or withholds (no reveal on the last line);
    3. continuity: from episode 2 on, the episode names a person or place from the previous summary;
    4. length: within MIN_S-MAX_S from `seconds`, or `estimate_seconds`;
    5. ending: the last line asks to subscribe and names "Ep. {n+1}";
    6. ad-safe: no `AD_RISK` match in any `say`;
    7. Lantern only: facts match the season's source (`fact_check` against the source text, saved in the
       season folder as `source.txt` by `create`).
  - `as_skit(ep: dict) -> dict`, a skit dict `{"lines", "locations", "props", "title"}` for
    `skit_video` / `skit_motion`.

- [ ] **Step 1: Write the failing tests:**
  - `test_parse_episode_good` (Lantern and skits fixtures): chapters 4-6; every line has a valid `face` and
    `do`; Lantern lines have `who == "You"` and `narrated`.
  - `test_parse_episode_rejects` (Review Focus 1): no chapters, an unknown `who`, an empty `say`, a chapter
    with no lines, or 3 chapters each raise ValueError. `write_episode` with a stub Gemini that fails once and
    then succeeds returns the second reply; failing twice raises.
  - `test_episode_checks`: a fixture passes all checks. Each mutation fails exactly its check: neutral first
    face; a chapter ending on its reveal; episode 2 missing the previous summary's place; 300 s; no "Ep. 4";
    a `say` with "corpse"; Lantern `fact_check` returning a fix note.
  - `test_episode_prompt`: the prompt holds the season premise, the previous summaries, the arc line for
    episode n, a forbidden list of earlier cold opens, and `MIN_S`/`MAX_S` as words (about 1,300-1,500
    words).
- [ ] **Step 2: Run** `test_episode.py`. Expected: FAIL.
- [ ] **Step 3: Implement** `episode.py`. The prompt's shape comes from the spec's "Episode script" section.
  Lantern lines are second-person narration, and invented drama is framed as "you" living the legend. Skit
  chapters open with a narrator card line (`who` = a cast member, `say` = "Prank War, Day 12.").
- [ ] **Step 4: Run** every suite. Expected: OK.
- [ ] **Step 5: Commit** `feat: episode scripts in chapters, with their checks`.

### Task 5: The landscape renderer

**Files:**
- Modify: `skit_video.py` (the constants block at lines 33-73, `_frames` for `narrated`, `_drawn` for `size`,
  and `main` for `--plain`)
- Test: `test_skit_video.py`

**Interfaces:**
- Consumes: `series.cast` (Task 3), `pipeline.draw(size=...)` and `WIDE` (Task 1).
- Produces:
  - `PROFILE = os.environ.get("SKIT_PROFILE", "portrait")`, read at import. Portrait keeps every current
    value. Landscape sets:
    - `W, H = 1920, 1080`, `CAPTION_Y = 990`, `CAPTION_SIZE, REVEAL_SIZE = 64, 84`;
    - `TWO_FEET = 900`, `TWO_TALL = 0.62 * H`, `FALL_TALL = 0.5 * H`, `TWO_X = 0.16 * W`;
    - the dependent constants recomputed from these.
  - A line with `narrated: True` keeps the mouth at 0.
  - `_mix(skit, wavs, times, seed, chapters: list[float] | None = None)`: with chapter start times, the music
    bed changes track at each chapter (a different track per chapter, seeded by chapter, 1 s crossfade).
    Without them it behaves as today.
  - `_drawn(folder, style, prompts, size=(pipeline.IMAGE_W, pipeline.IMAGE_H))`.
  - CLI: `python skit_video.py --plain <job>` reads `job/plain.json`
    (`{"cast": key, "skit": {...}, "wavs": [...], "times": [[a, b], ...], "images": {...}, "props": {...},
    "chapters": [...]}`)
    and writes `job/plain.mp4` (captions off, sound mixed and levelled) through the existing `_encode`.

- [ ] **Step 1: Write the failing tests:**
  - `test_landscape_profile_in_a_child`: run
    `python -c "import skit_video as v; print(v.W, v.H, v.CAPTION_Y)"` with `SKIT_PROFILE=landscape`, and
    expect `1920 1080 990`. In this process, `skit_video.W, H` are still `1080, 1920`.
  - `test_landscape_figures_fit`: in a child with `SKIT_PROFILE=landscape`, draw `_frames` for a 3-line skit
    with two characters in two-shot, medium and close shots. Every pixel of ink lies inside the 1920x1080
    frame with a 20 px margin, and no head centre is below `CAPTION_Y - 120`.
  - `test_narrated_mouth_shut`: a narrated line's frames match those of the same line with a silent wav.
  - `test_music_per_chapter`: `_mix` with `chapters=[0, 5]` on 10 s of lines asks `_music` for two tracks (stub
    it); without `chapters` it asks once, as today.
  - `test_plain_cli`: on a temporary job with `plain.json` (2 silent wavs and no images), run the CLI in a
    child process. The output is 1920x1080 at 24 fps, and its audio is as long as the lines.
- [ ] **Step 2: Run** `test_skit_video.py`. Expected: FAIL.
- [ ] **Step 3: Implement** the profile switch in the constants block, the `narrated` mouth, `_drawn`'s `size`,
  and `--plain` in `main`. Vertical renders are untouched.
- [ ] **Step 4: Run** every suite. Expected: OK, including every existing `test_skit_video` test (portrait
  unchanged). Look at one landscape still from `test_landscape_figures_fit`, saved to `out/`.
- [ ] **Step 5: Commit** `feat: the skit renderer draws 16:9 in a child process, for episodes`.

### Task 6: Episode motion graphics

**Files:**
- Create: `episode_motion.py`
- Test: `test_episode_motion.py`

**Interfaces:**
- Consumes: `motion.project` and `motion.render`; the vendored fonts in `assets/fonts/` (`cinzel-700`,
  `oswald`, `nunito-900`).
- Produces: `page(ep: dict, times: list[tuple[float, float]], kind: str, season_title: str, n: int) -> str`, a
  1920x1080 HyperFrames page over `assets/base.mp4` showing:
  - a title card at the first chapter-1 line ("SEASON TITLE · EP. n · DAY 9");
  - a DAY card at every chapter start (1.6 s);
  - subtitles at the bottom (`top` 950-1040), 2-7 words per card, in sync with each line's span;
  - an end screen for the last 15 s: subscribe, a bell, and "Next: Ep. n+1" (or "Season finale" when
    `n == episodes_planned`).
  - Styles: Lantern uses Cinzel and Oswald with amber; skits use Nunito with the speaker's colour.

- [ ] **Step 1: Write the failing test** `test_page`, built from a 2-chapter fixture with known `times`:
  - the title card and the DAY cards sit at the chapter start times (`data-start`);
  - the subtitles cover every line's span;
  - the end card starts at `total - 15`;
  - "Next: Ep. 4" appears for n=3 of 8, and "Season finale" for n=8 of 8;
  - there is no `http` URL, and the root is `data-width="1920" data-height="1080"`.
- [ ] **Step 2: Run** `test_episode_motion.py`. Expected: FAIL.
- [ ] **Step 3: Implement**, following `lantern_motion.py` and `skit_motion.py`'s structure and offline
  assets.
- [ ] **Step 4: Run** every suite. Expected: OK.
- [ ] **Step 5: Commit** `feat: episode cards, subtitles and end screen`.

### Task 7: Rendering an episode

**Files:**
- Create: `episode_video.py`
- Test: `test_episode_video.py`

**Interfaces:**
- Consumes:
  - `skit_video.spans`, `line_seconds` and `STYLE`/`PROP_STYLE`;
  - `--plain` (Task 5) and `episode_motion.page` (Task 6);
  - `motion.ready`/`project`/`render`;
  - `pipeline.run_cmd`, `pipeline.Cancelled`, `pipeline.draw`, `pipeline.WIDE`.
- Produces:
  - `season_images(folder: Path, ep: dict) -> tuple[dict[str, Path], dict[str, Path]]`. Backgrounds are cached
    in `folder/backgrounds/` and shared by the season; props go in `folder/props/`. Both are drawn at `WIDE`.
    Each new image gets one Gemini look (`pipeline.gemini` with the image: does it show the prompt's subject,
    with no people in a background and no text?). It is redrawn once on a no, and kept on a Gemini error.
  - `timings(wavs: list[Path], ep: dict) -> list[tuple[float, float]]`, from `skit_video.spans` with no freeze.
  - `chapter_marks(ep: dict, times) -> list[tuple[float, str]]`:
    - the first mark is `(0, "Cold open")`, then one per chapter (`"Day 9: <title>"`);
    - any mark under 10 s from the next merges into it;
    - fewer than 3 marks gives `[]`.
  - `render_episode(job: Path, ep: dict, key: str, wavs: list[Path], images, props, say, cancelled) -> Path`:
    - writes `plain.json` and runs `skit_video.py --plain` in a child process with `SKIT_PROFILE=landscape`
      through `run_cmd`, so Cancel kills it;
    - then the motion page writes `video.mp4`. If motion fails, ffmpeg subtitles are burned in with an ASS
      file sized for 1920x1080.
    - `plain.mp4`, `plain.json` and `motion/` are always removed afterwards.
  - `episode_thumbnail(job: Path, ep: dict, season: dict, n: int, images: dict) -> Path`, a 1280x720
    `job/thumbnail.jpg` showing the hero (posed), the episode's first location, `ep["thumb"]` in large text, and
    a badge "EP. n" or the episode's first DAY.

- [ ] **Step 1: Write the failing tests:**
  - `test_chapter_marks`: marks for `[0, 42, 130, 220, 330]` give 5 marks starting at 0. A chapter at 5 s
    merges into its neighbour. Two chapters give `[]`.
  - `test_cancel_kills_the_child` (Review Focus 4): with `run_cmd` stubbed to raise `pipeline.Cancelled`,
    `render_episode` re-raises, and `plain.json`, `plain.mp4` and `motion/` are gone. A RuntimeError from
    `motion.render` falls back to the ASS burn (stub `run_cmd` for ffmpeg), and `video.mp4` is written.
  - `test_season_images_cached`: two episodes sharing a location call the stubbed `draw` once for it, with
    `size=WIDE`. A stubbed Gemini answering no redraws that image once; a Gemini error keeps it.
  - `test_thumbnail_size`: the output is 1280x720 and the badge text is in the drawn ASS/PIL input (assert on
    the ffmpeg arguments or the drawn text list, whichever the implementation uses).
- [ ] **Step 2: Run** `test_episode_video.py`. Expected: FAIL.
- [ ] **Step 3: Implement** `episode_video.py`.
- [ ] **Step 4: Run** every suite. Expected: OK.
- [ ] **Step 5: Commit** `feat: render a 16:9 episode with cards, subtitles and its thumbnail`.

### Task 8: Running an episode job

**Files:**
- Modify: `runner.py` (`advance` dispatch at about line 178, `_advance_skit`'s cast, `REMADE`, and a new
  `_advance_episode` and `new_episode`)
- Test: `test_runner.py`

**Interfaces:**
- Consumes: Tasks 3, 4 and 7; `_voice_lines(job, data, cast)` (unchanged: a Lantern line's `who` "You" voices
  with `VOICE_FILE`); `_promote`, `_check`, `_on_card`, `_wait_to_draw`, `start`.
- Produces:
  - `new_episode(key: str) -> Path`. It refuses (ValueError) when `series.current(key)` is None or an
    episode job of that season is not yet `rendered`, `done` or `rejected`. It creates
    `pipeline.new_job(f"{title} Ep. {n}", channel=key)` with `episode.json` `{"season": slug, "n": n}`.
  - `advance` sends a job with `episode.json` to `_advance_episode`, ahead of the skit branch.
  - `_advance_episode(job, say)` steps, each keeping its work:
    1. Write the script with `write_episode` into `job/episode_script.json` (`episode.json` stays the marker).
    2. Run the checks. If any fail, call `rework_episode` once and keep the better result.
    3. Promote `drafted` to `script_ok`.
    4. Draw `season_images` (under `_wait_to_draw`), then voices with `_voice_lines(job, episode.as_skit(ep),
       series.cast(key))`.
    5. Promote to `images_ok`.
    6. `render_episode`, then `episode_thumbnail`.
    7. Promote to `rendered`.
    8. `series.record(folder, n, job, ep["day_range"], ep["summary"])`.
    9. `episode_shorts.make_shorts(job)` (Task 9), in a try that logs and never undoes the episode.
  - `_advance_skit(job, say, cast=None)`: `cast` defaults to `_skit_cast()`.
  - `REMADE` gains `"episode_script.json"` and `"plain.json"`.

- [ ] **Step 1: Write the failing tests:**
  - `test_episode_runs_to_video`: with every heavy step stubbed (Gemini, draw, voices, render, thumbnail,
    make_shorts), `advance` on a new episode job ends `rendered`. The log holds the steps in order, the
    season has the episode recorded, and `make_shorts` was called once.
  - `test_new_episode_refuses`: a finished season raises; an unfinished episode job of the season raises;
    otherwise the next `n` is made.
  - `test_episode_retry_keeps_work`: a job whose voices exist skips `_voice_lines`' Gemini/voice calls on
    Retry.
- [ ] **Step 2: Run** `test_runner.py`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** every suite. Expected: OK.
- [ ] **Step 5: Commit** `feat: episode jobs run from script to video, then record the season`.

### Task 9: Shorts from each episode

**Files:**
- Create: `episode_shorts.py`
- Modify: `runner.py` (`advance`: a job with `from_episode.json` takes the skit path with `series.cast(key)`),
  `skit_motion.py` (an optional end label)
- Test: `test_episode_shorts.py`, `test_skit_motion.py`

**Interfaces:**
- Consumes: `episode.as_skit`, `series.season_of`, `pipeline.gemini`, `pipeline.new_job`, `runner.start`,
  `runner.advance`.
- Produces:
  - `pick_moments(ep: dict, times) -> list[tuple[int, int]]`: 2-3 `[first, last]` line ranges of 30-45 s each.
    Each starts on a hook line and ends before its chapter's reveal. They don't overlap, and none includes the
    closing chapter.
  - `make_shorts(job: Path) -> list[Path]`, creating one job per moment:
    - topic: `"{title} Ep. {n}: {first line}"`, on the episode's channel, status `script_ok`;
    - `skit.json`: the moment's lines; title, description and tags from Gemini in the Shorts title rules;
      `"episode_label": "Full episode: {title} Ep. {n}"`;
    - `lines/NN.wav` copied from the episode, and `backgrounds/` and `props/` copied from the season images;
    - `from_episode.json` `{"season", "n", "episode_job"}`.
    - Each job starts with `runner.start(runner.advance, short_job)`.
  - `skit_motion.page(..., end_label: str = "")`: when set, a 2 s card with `end_label` closes the Short.

- [ ] **Step 1: Write the failing tests:**
  - `test_pick_moments`: on a fixture with known times, a stub Gemini returns ranges. Overlapping, too-long or
    closing-chapter ranges are dropped, and 2-3 remain.
  - `test_make_shorts_jobs`: each job has `from_episode.json`, the copied wavs (the same bytes), and a
    `skit.json` whose lines match the range. It starts as `script_ok` on the episode's channel.
  - `test_episode_short_uses_season_cast`: `advance` on a Lantern `from_episode` job calls `_advance_skit` with
    `series.cast("lantern")`.
  - `test_end_label` in `test_skit_motion.py`: the label card appears in the last 2 s.
- [ ] **Step 2: Run** the new suites. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** every suite. Expected: OK.
- [ ] **Step 5: Commit** `feat: each episode yields 2-3 vertical Shorts that point to it`.

### Task 10: Posting an episode

**Files:**
- Modify: `uploader.py` (an episode branch in `upload`, and `add_to_playlist`), `pipeline.py` (`posted_title`
  and `caption` for episodes) and `runner.py` (`kit`/post.txt for episodes)
- Test: `test_uploader.py`, `test_pipeline.py`

**Interfaces:**
- Consumes: `episode_video.chapter_marks`, `series.load`, `series.save` and `series.season_of`.
- Produces:
  - The episode's posted title: `"{season title} Ep. {n}: {day_range} | {ep title}"`, cut to 100 characters,
    with no `#shorts`.
  - Its description: `ep["description"]`, then "Chapters:" with `MM:SS label` lines from `chapter_marks`,
    then the existing credits, then a comment question.
  - Tags `ep["tags"]`; category `CATEGORY` (Lantern) or `COMEDY` (skits); the thumbnail as today.
  - `add_to_playlist(youtube, folder: Path, video_id: str) -> str`:
    - creates the playlist with `playlists.insert` (public, titled after the season) once, and saves
      `playlist_id` to `season.json`;
    - then calls `playlistItems.insert`.
  - After a successful episode upload, every `from_episode` Short job of that episode that isn't posted yet
    gets `"\n\nFull episode: {url}"` added to its `skit.json` description.

- [ ] **Step 1: Write the failing tests:**
  - `test_episode_post_text`: the title has no `#shorts` and is at most 100 characters. The description has
    "Chapters:" with a first line `00:00 Cold open` and at least 3 lines.
  - `test_episode_upload_and_playlist`: with a stub YouTube, the insert body's category is 24 or 23. The
    playlist is created once across two episodes of the season, and `playlistItems.insert` is called with the
    video id.
  - `test_playlist_failure_keeps_video` (Review Focus 5): `playlistItems.insert` raising HttpError leaves
    `youtube.txt` saved and raises a clear error. A second `upload` call doesn't insert the video again and
    retries only the playlist add.
  - `test_shorts_get_episode_link`: an unposted `from_episode` Short's description gains the link; a posted one
    is untouched.
- [ ] **Step 2: Run** the suites. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** every suite. Expected: OK.
- [ ] **Step 5: Commit** `feat: post episodes with chapters, into their season's playlist`.

### Task 11: The Series panel

**Files:**
- Modify: `web.py` (a new `series_panel(ch)` on the home rail after `niche_panel`; the routes
  `/series/propose`, `/series/new` and `/series/next`; and the episode job page's chapters and Shorts), plus its
  CSS in the existing tokens.
- Test: `test_web.py`

**Interfaces:**
- Consumes: `series.current`, `load`, `propose`, `create`; `runner.new_episode`, `runner.start`; the job page
  helpers.
- Produces:
  - **The panel:**
    - with no current season, a **New season** button that posts to `/series/propose`;
    - the proposals are cached in `JOBS/.premises-<key>.json` and shown as 3 choices, each posting to
      `/series/new` with `pick=i`;
    - with a season, its title, "Ep. {made} of {planned} · {last day_range}", the last summary, and **Make next
      episode**, which posts to `/series/next`.
  - **Routes:**
    - `/series/next` redirects to `/?started=<job>` (the Start now animation);
    - it returns 409 when `runner.new_episode` raises.
    - `/series/new` creates in the background (`runner.start`) and shows "Writing the season…" until it's
      done.
  - **The episode job page:** chapters with their times, `episode_checks` (with Fix all calling
    `rework_episode`), links to its Shorts jobs, and, once posted, the one Studio step the API can't do:
    "End screen: Import from video".

- [ ] **Step 1: Write the failing tests:**
  - `test_series_panel_states`: no season shows New season; the proposals show 3 choices; a current season
    shows the title, the "Ep. 2 of 6" text and Make next episode. Lantern and Roommate Wars each show their own
    season.
  - `test_series_next_refuses` (Review Focus 2): `/series/next` on a finished season, or while an episode is
    unfinished, returns 409 and makes no job. A good press redirects to `/?started=`.
  - `test_episode_job_page`: the chapters with times, the checks and the Shorts links render. Every existing
    page still renders, and the existing Up next and Start now assertions still pass.
- [ ] **Step 2: Run** `test_web.py`. Expected: FAIL.
- [ ] **Step 3: Implement** with the existing CSS tokens. There is no JavaScript, because the CSP only allows
  the hash-pinned `COPY_JS`.
- [ ] **Step 4: Run** every suite. Expected: OK.
- [ ] **Step 5: Commit** `feat: the Series panel: new season, next episode, story so far`.

### Task 12: End-to-end check before going live

**Files:**
- Work in the scratchpad only; no repo files change unless a fix is needed.

- [ ] **Step 1:** Make one season per channel on scratch copies: a temporary `JOBS`, a copied cast and voices,
  `LOCAL_IMAGES=cloud` (or the GPU when the dashboard is idle). Then run episode 1 of each through `advance`.
- [ ] **Step 2:** Check each episode against the spec:
  - the hook within 10 s;
  - the title card and DAY cards;
  - the hero is the same in every shot, and Lantern's creature matches its `creature` text;
  - subtitles are in sync and never cover a face;
  - the end screen's "Next: Ep. 2";
  - chapter times are valid (the first at 00:00, at least 3, each at least 10 s);
  - the length is 8-10 min;
  - the 2-3 Shorts it made are vertical, carry the "Full episode" card, and have Shorts-rule titles.
  - Tile frames every 30 s plus every card into contact sheets and look at them.
- [ ] **Step 3:** Fix what fails in its own task's files, with a test, and commit. Then rerun step 2 on the
  fixed parts.
- [ ] **Step 4:** Run all suites. Restart the dashboard only when no job is in `drafted`, `script_ok`,
  `images_ok` or `clipping`. Tell the other sessions first.
