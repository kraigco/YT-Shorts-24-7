# Roommate Wars Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a second channel of 30–60 s vertical stickman prank skits (Roommate Wars), made on this PC and picked with a
channel switch on the existing dashboard.

**Architecture:**
- **Phase A** adds only new files: the stickman drawer, the skit script, voices, sound effects and the skit renderer. It
  ends with a 15–20 s test scene, which the user approves.
- **Phase B** wires the skit channel into the shared files: pipeline, runner, web, uploader and analytics. Another
  Claude session also edits those files, so Phase B starts only after coordinating with it.

**Tech Stack:**
- Python 3.12 (`.venv`), plus pycairo (new) for drawing;
- numpy and scipy (installed) for sound;
- ffmpeg for encoding;
- the existing `pipeline.gemini`, `pipeline.draw` and `pipeline.add_whooshes`;
- Pocket TTS (installed) as the first voice engine.

**Spec:** `docs/superpowers/specs/2026-10-27-stickman-skits-channel-design.md`

## Global Constraints

- **Cost and licenses:**
  - $0: no paid API, credits or services;
  - every voice, sound and music source must be cleared for commercial use: original, CC0, MIT or Apache 2.0;
  - OmniVoice is never used (CC-BY-NC).
- **Video:** 1080x1920, 24 fps, 30 to 60 s. Every Short is uploaded as not made for kids.
- **Exact lists:**
  - faces: `neutral, angry, shocked, laughing, smug, scared`;
  - actions: `none, walk_in, walk_out, point, facepalm, shrug, hands_up, jump, fall, shake`;
  - an unknown face falls back to `neutral` and an unknown action to `none`, never an error.
- **Script rules:**
  - the cold-open first line is 10 words or fewer, with a non-neutral face;
  - there is a sound effect at 0 s and a big caption from frame 1;
  - there is a cut, face change or action at least every 3 s;
  - one line has `"reveal": true` and starts in the last quarter;
  - a line containing "subscribe" comes after the reveal;
  - the video ends with a hard cut (no fade), so the loop returns to the opening.
- **Final loudness:** -14 LUFS, by passing the finished video through `pipeline.add_whooshes(video, [], out)`.
- **Tests:** plain-assert scripts run as `.venv\Scripts\python test_x.py`, printing `OK <n> tests`, like the existing
  ones.
- **Shared files:** don't edit `pipeline.py`, `runner.py`, `web.py`, `uploader.py`, `analytics.py` or the existing
  tests until the other session has confirmed by SendMessage (`yt-shorts-24-7-96`) that the file is free. Phase A
  never edits them.
- **Git:** commit each task; land it on main (user rule: always merge); push only on request.
- **Secrets:** API keys live only in `.env`. `channels/skits/youtube_token.json` stays git-ignored (the root
  `.gitignore`'s `youtube_token.json` pattern covers it).
- **Uploads:** never automatic, only via the dashboard button.

## Review Focus

1. **Gemini names a speaker who isn't in the cast** (for example "Narrator"). Expected: `parse_skit` raises
   `ValueError` naming the speaker; the job shows it and offers Retry, and nothing is half-made. Test in Task 3.
2. **A long caption** (25+ characters, a long word, quotes, an emoji). Expected: it wraps to at most 3 lines inside 1000
   px and never runs off the frame. Test in Task 6.
3. **A line names a location that doesn't exist, or the skit has no locations.** Expected: the first location is used;
   with none, a plain muted backdrop. Test in Task 6.
4. **A silent or near-empty voice clip.** Expected: the line still lasts at least 0.4 s and the mouth stays closed. Test
   in Task 6.
5. **Existing Lantern jobs with no `channel.txt`.** Expected: they stay on Lantern Tales and behave exactly as before.
   Test in Task 8.

---

## Phase A: new files only. Tasks 1–5 run in parallel, each in its own worktree; then Task 6.

### Task 1: Voice trial (spike, throwaway)

**Files:**
- Create: `tools/voice_trial.py`, a throwaway kept for re-runs;
- Create: `out/voice-trial/<engine>/NN.wav`, git-ignored;
- Modify: `.gitignore`, to add `out/` and `.venv-voices/`.

**Interfaces:** Produces wav files `out/voice-trial/<engine>/01.wav` … `06.wav`, one per line of
`channels/skits/test_scene.json` (Task 3 creates that file; until then, use the 6 lines below). Also produces a timing
table in the task report.

- [ ] **Step 1:** Make `.venv-voices` (`py -3.12 -m venv .venv-voices`), so torch versions can't break the main venv.
  Install `kokoro`, `chatterbox-tts` and CosyVoice2-0.5B (FunAudioLLM, from its README). If one won't install or run on
  this PC (GTX 1050 Ti 4 GB, i5-4570), drop it and say why.
- [ ] **Step 2:** Before generating anything, check each model's license on its Hugging Face page. Write down the exact
  license line. Note CosyVoice2's "academic purposes only" wording.
- [ ] **Step 3:** Generate the 6 lines with each engine, using the voices below. For Chatterbox, use an exaggeration of
  0.7 on shocked and angry lines. Also generate them with Pocket TTS from the main `.venv`. Lines (speaker, face):
  1. Ben, shocked: "Jake. Why is the fridge SCREAMING?"
  2. Jake, smug: "No idea. Maybe it's hungry."
  3. Ben, angry: "Fridges don't get hungry, Jake."
  4. Jake, laughing: "This one does. Open it."
  5. Mia, smug (the reveal): "Relax. I swapped your phone ringtone. You're the fridge."
  6. Jake, laughing: "Subscribe, or Mia pranks you next!"

  Voices:

  | Speaker | Pocket TTS | Kokoro | Chatterbox and CosyVoice |
  |---|---|---|---|
  | Jake | `michael` | American male | a bright male prompt |
  | Ben | `marius` | a second male | a second male |
  | Mia | `eve` | American female | a female prompt |
- [ ] **Step 4:** Time each engine: seconds to make all 6 lines, after the model has loaded. Report a table of engine,
  license, load time, generation time and real-time factor. **Expected:** at least Pocket TTS works. The engine that
  will be picked makes 60 s of speech in 5 minutes or less.
- [ ] **Step 5:** Commit `tools/voice_trial.py` and `.gitignore`. Never commit the wav files.

### Task 2: Stickman drawing

**Files:** Create `stickman.py` and `test_stickman.py`. Add `pycairo` to `requirements.txt` and install it into `.venv`.

**Interfaces, produced** (used by Tasks 3 and 6):

```python
FACES = ("neutral", "angry", "shocked", "laughing", "smug", "scared")
ACTIONS = ("none", "walk_in", "walk_out", "point", "facepalm", "shrug", "hands_up", "jump", "fall", "shake")
ACCESSORIES = ("cap", "glasses", "ponytail", "mustache")

@dataclass(frozen=True)
class Character:
    name: str
    accessory: str                       # one of ACCESSORIES; anything else draws no accessory
    color: tuple[float, float, float]    # 0-1 RGB: accessory and caption color

@dataclass(frozen=True)
class Pose:
    face: str = "neutral"
    action: str = "none"
    t: float = 0.0       # seconds into the action: walk cycle, jump arc, fall
    mouth: int = 0       # 0 closed, 1 half, 2 open
    blink: bool = False
    facing: int = 1      # 1 faces right, -1 faces left

def draw_character(ctx: "cairo.Context", who: Character, pose: Pose, x: float, y: float, height: float) -> None
    # x, y: feet position in px; height: top of head to feet in px
def snapshot(who: Character, pose: Pose, w: int = 400, h: int = 800) -> bytes
    # draws one character on a transparent w x h surface (feet at (w/2, h*0.95), height h*0.9); returns ARGB32 bytes
```

**Look:**
- a round, pale head (#F2EFE6) with a 6% dark outline, in the DISCIPLINE style;
- a black stroke body and limbs, with a line width of 4.5% of the height and round caps;
- faces built from brows, eyes and mouth shapes; `mouth` picks closed, half or open within the face's mouth;
- `shake` jitters ±2% of the height;
- `jump` follows a 0.6 s arc of 15% of the height;
- `fall` rotates the body to lying over 0.5 s;
- `walk_*` swings the legs at 2 steps a second (the renderer moves `x`).

- [ ] **Step 1: Write the failing tests** in `test_stickman.py`:
  - `test_same_pose_same_pixels`: snapshot twice, then compare: `a == b`.
  - `test_unknown_face_and_action_fall_back`: `snapshot(c, Pose(face="furious")) == snapshot(c, Pose())` and
    `snapshot(c, Pose(action="moonwalk")) == snapshot(c, Pose())`.
  - `test_every_face_and_action_shows`: for each face other than neutral, and each action other than none at t=0.3,
    the snapshot differs from `Pose()`.
  - `test_open_mouth_shows_more_dark`: count of pixels with alpha above 200 and R below 80 in the head box is greater
    with `mouth=2` than with `mouth=0`.
  - `test_blink_and_facing_change_pixels`.
  - `test_accessories_differ`: each accessory's snapshot differs from the others.
- [ ] **Step 2: Run them.** `.venv\Scripts\python test_stickman.py`. **Expected:** ModuleNotFoundError, or the tests
  fail.
- [ ] **Step 3: Implement `stickman.py`** to the interfaces above.
- [ ] **Step 4: Run them again.** **Expected:** `OK 6 tests`. Then save a contact sheet, every face × every action at
  t=0.3, to `out/stickman-sheet.png` and look at it. Fix anything that doesn't read as the intended face or pose.
- [ ] **Step 5: Commit** `stickman.py`, `test_stickman.py` and `requirements.txt`.

### Task 3: Skit script

**Files:** Create `skit.py`, `test_skit.py`, `channels/skits/cast.json` and `channels/skits/test_scene.json`.

**Interfaces:**
- **Consumes:**
  - `stickman.Character`, `FACES` and `ACTIONS` (Task 2);
  - `sfx.NAMES` (Task 5); until that merges, import it with a fallback to the same tuple:
    `("whoosh", "bonk", "splash", "pop", "crash", "sting", "boing")`;
  - `pipeline.gemini(prompt, json_mode=True) -> str`, read-only use.
- **Produces:**

```python
WORDS_PER_SECOND = 2.6
SUBSCRIBE = re.compile(r"\bsubscribe\b", re.IGNORECASE)
def load_cast(path: Path) -> dict[str, tuple[Character, str]]      # name -> (character, voice id)
def parse_skit(raw: str, cast: dict) -> dict                         # validated skit; ValueError if unusable
def estimate_seconds(text: str) -> float                             # max(0.8, words / WORDS_PER_SECOND)
def skit_checks(skit: dict, seconds: list[float] | None = None) -> list[tuple[bool, str]]
def write_skit(topic: str, cast: dict, niche: str) -> dict           # Gemini, then parse_skit
def rework_skit(skit: dict, topic: str, cast: dict, niche: str) -> dict  # rewrite fixing failed checks
```

**The skit dict:**

```json
{"title": str, "description": str, "tags": [str], "thumb": "2-4 words",
 "locations": {"name": "background prompt"}, "reveal_key": "the twist in 1-3 words",
 "lines": [{"who": str, "say": str, "face": str, "do": str, "sfx": str, "where": str, "reveal": bool}]}
```

**`parse_skit` rules:**
- strips ```` ``` ```` fences;
- raises `ValueError` for: no lines; a `who` not in the cast (the message names it); a missing title;
- an unknown face becomes `neutral`, an unknown `do` becomes `none`, an unknown `sfx` becomes `""`;
- an unknown `where` becomes the first location;
- a missing `reveal` becomes false.

**`skit_checks`** returns exactly these 5 checks, in this order. `seconds` holds per-line durations, estimated when
`None`; lines are spaced by `GAP = 0.15`.
1. **Cold open:** the first line has 10 words or fewer and a face that isn't neutral.
2. **Reveal:**
   - at least one line has the reveal flag;
   - the first one starts at or after 75% of the total;
   - no word of `reveal_key` (3+ letters, any case) appears in the first line.
3. **Subscribe:** a line after the reveal matches `SUBSCRIBE`.
4. **Pattern interrupt:** the longest stretch without a change is 3.0 s or less. A change is a new speaker, a new face,
   or an action other than none.
5. **Length:** 30 to 60 s in total.

**`SKIT_PROMPT`** carries:
- the spec's cold-open rules, including "write 3 candidate opening lines, keep the strongest as line 1";
- the story shape: tease, how it happened, escalation, reveal, subscribe;
- harmless pranks only;
- 8 to 16 lines and 1 or 2 locations;
- the exact face, action and sound-effect lists;
- the cast's names and roles;
- the JSON shape above.

**`cast.json`:**

```json
[{"name": "Jake", "role": "the prankster", "accessory": "cap", "color": "#D9473B", "voice": "michael"},
 {"name": "Ben", "role": "his roommate, who always falls for it", "accessory": "glasses", "color": "#3B7DD9", "voice": "marius"},
 {"name": "Mia", "role": "the smart one, who pranks back", "accessory": "ponytail", "color": "#3BB273", "voice": "eve"},
 {"name": "Mr. Grumble", "role": "the landlord", "accessory": "mustache", "color": "#9B59B6", "voice": "javert"}]
```

**`test_scene.json`:** the 6 lines from Task 1 as a full skit:
- one location, "kitchen";
- line 5 has `reveal: true`;
- `reveal_key` "ringtone";
- `sfx` "sting" on line 1 and "boing" on line 5.

- [ ] **Step 1: Write the failing tests:**
  - `test_parse_fills_defaults` covers the unknown face, `do`, `sfx` and `where`, and a missing `reveal`.
  - `test_parse_rejects_unknown_speaker`: raises `ValueError` and "Narrator" is in the message.
  - `test_checks_pass_on_a_good_skit`: built with `seconds` that total 40 s, all 5 checks pass.
  - `test_each_check_fails_on_its_break`, five cases:
    - first line of 11 words;
    - neutral first face;
    - reveal at 50%;
    - `reveal_key` word in the first line;
    - no subscribe after the reveal;
    - one line of 3.5 s with no change;
    - 25 s in total.
  - `test_write_skit_uses_gemini`: stub `pipeline.gemini` to return fenced JSON. The returned skit is parsed, and the
    prompt contains every cast name and "subscribe".
  - `test_test_scene_loads`: `parse_skit` of `test_scene.json` with `load_cast(cast.json)` works and has 6 lines.
- [ ] **Step 2: Run them.** `.venv\Scripts\python test_skit.py`. **Expected:** they fail.
- [ ] **Step 3: Implement `skit.py`** and the two JSON files.
- [ ] **Step 4: Run them again.** **Expected:** `OK 6 tests`.
- [ ] **Step 5: Commit.**

### Task 4: Voices

**Files:** Create `voices.py` and `test_voices.py`.

**Interfaces:** Produces, for Task 6:

```python
def speak(text: str, voice: str, face: str, out: Path) -> Path
    # writes a 16-bit mono wav, lead-in trimmed to 0.05 s; returns out
ENGINE: object
    # has generate(text: str, voice: str, face: str) -> tuple[int, numpy.ndarray]  (rate, int16 samples)
```

- `PocketEngine` is the default `ENGINE`. It loads `pocket_tts.TTSModel` once and caches a state for each voice, using
  `get_state_for_audio_prompt(voice)`. It ignores `face`.
- One lock is shared across calls.
- The lead-in trim keeps from the first sample with |x| > 1000, less rate/20. That is the same rule as
  `pipeline.narrate`, copied rather than imported, because pipeline.py is shared.
- `speak` writes through `out.with_suffix(".tmp.wav")`, then replaces `out`.

- [ ] **Step 1: Write the failing tests** with a fake engine (`voices.ENGINE = Fake()`):
  - `test_speak_trims_lead_in`: 0.5 s of silence, then a tone. The output starts within 0.06 s of the tone.
  - `test_speak_writes_atomically`: there is no `.tmp.wav` left behind, and `wave.open` reads the file.
  - `test_speak_passes_voice_and_face`: the fake records its arguments.
- [ ] **Step 2: Run them.** **Expected:** they fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them again.** **Expected:** `OK 3 tests`. Then run one real line by hand with Pocket TTS
  `michael`, and listen.
- [ ] **Step 5: Commit.**

### Task 5: Sound effects and comedy music

**Files:**
- Create `sfx.py` and `test_sfx.py`;
- Modify `tools/music.py`: add `"comedy"` at the end of `MOODS`, plus `_comedy` in `COMPOSERS`, plus a `--mood` option
  on `main` that limits the run to one mood;
- Modify `test_music.py`.

**Interfaces:**

```python
NAMES = ("whoosh", "bonk", "splash", "pop", "crash", "sting", "boing")
def sound(name: str, rate: int = 44100) -> numpy.ndarray   # float32 mono, peak in (0.05, 0.5]; unknown name -> empty
```

- All sounds are original synthesis, so there are no downloads and no license question. This is a ruling against the
  spec's "CC0 packs" example, and it's simpler.
- `whoosh` reuses `pipeline.whoosh()`, scaled.
- The others:
  - `bonk`: a low thump with a click;
  - `splash`: a burst of band-passed noise;
  - `pop`: a short noise burst with a pitch drop;
  - `crash`: noise with a long decay;
  - `sting`: a short major-chord stab;
  - `boing`: a sine with a falling pitch wobble.
- Each is 0.15 to 1.0 s long, with a 5 ms fade in and out.
- **`_comedy` music:** bouncy major plucks over a staccato bass, about 120 bpm, light. It is appended last to `MOODS`,
  so the seeds of the existing moods stay the same.

- [ ] **Step 1: Write the failing tests:**
  - `test_each_sound_is_short_soft_and_clickless`: length 0.15 to 1.0 s, peak in (0.05, 0.5], and the first and last
    5 ms below 0.01.
  - `test_sounds_differ`: each pair has a correlation below 0.9.
  - `test_unknown_sound_is_empty`.
  - In `test_music.py`, assert `"comedy" in MOODS` and that `render("comedy", 1, 10)` isn't silent.
- [ ] **Step 2: Run them.** **Expected:** they fail.
- [ ] **Step 3: Implement.** Then run `.venv\Scripts\python tools\music.py --mood comedy` to write `comedy_01..04.mp3`
  into the bgm folder.
- [ ] **Step 4: Run them again.** **Expected:** `test_sfx` OK 3, and `test_music` OK. Listen to every sound once.
- [ ] **Step 5: Commit.**

### Task 6: Skit renderer and the test scene, ending at the user gate

**Files:** Create `skit_video.py` and `test_skit_video.py`.

**Interfaces:**
- **Consumes:** Tasks 2 through 5; `pipeline.draw(prompt, None) -> bytes` (a 720x1280 image);
  `pipeline.add_whooshes(video, [], out)` for -14 LUFS; `pipeline.bgm_folder()`.
- **Produces:**

```python
FPS, W, H, GAP, FREEZE, MIN_LINE = 24, 1080, 1920, 0.15, 0.5, 0.4
STYLE = "Flat simple 2D cartoon background, muted colors, clean thick outlines, empty scene with no people, vertical."
def spans(seconds: list[float]) -> list[tuple[float, float]]    # (start, end) per line; first starts at 0.0
def mouth_track(wav: Path, fps: int = FPS) -> list[int]          # per frame: 2 if RMS > 0.5*peak, 1 if > 0.15*peak, else 0
def shot_plan(skit: dict) -> list[dict]                          # per line: {"kind": "close"|"two", "who": str, "zoom": bool}
def caption_lines(ctx, text: str, size: float, max_px: float = 1000) -> list[str]   # at most 3 lines
def backgrounds(job: Path, skit: dict) -> dict[str, Path]        # job/backgrounds/<name>.png, drawn once
def render_skit(job: Path, skit: dict, cast: dict, wavs: list[Path], say=None) -> Path   # job/video.mp4
def skit_thumbnail(job: Path, skit: dict, cast: dict) -> Path    # job/thumbnail.jpg
# CLI: python skit_video.py --scene channels/skits/test_scene.json --voices out/voice-trial/<engine> --out out/test-scene-<engine>
```

**Rendering rules:**
- **Line lengths:** each line lasts `max(MIN_LINE, wav seconds)`. Lines are `GAP` apart. The reveal line is followed
  by a held frame of `FREEZE` s, with a "sting".
- **Shots:**
  - a close-up of the speaker is the default: centred, height 0.85·H, feet at 1.25·H;
  - a two-shot when the action is walk_in, walk_out, fall or jump: the speaker and the last other speaker at 0.3·W and
    0.7·W, height 0.42·H, feet at 0.86·H;
  - the reveal gets a snap zoom from 1.0 to 1.25 over 0.2 s.
- **Background:** the location's image, cover-fit. With no image, a flat #5B6577 backdrop.
- **Captions:** Arial Black, 96 px, or 134 px on the reveal line. Speaker color with a 10 px black outline, centred at
  y=1190, on from the line's first frame.
- **Sound:**
  - the line voices at their starts;
  - each line's sfx at its start, and line 1 always gets one ("sting" if empty);
  - the comedy bgm looped at 0.3 with a hard cut at the end, no fade;
  - mixed in numpy, written to `mix.wav`;
  - frames piped as raw BGRA to ffmpeg (`-f rawvideo -pix_fmt bgra -s 1080x1920 -r 24`), then libx264 crf 20 and AAC
    → `raw.mp4`;
  - then `pipeline.add_whooshes(raw, [], job/"video.mp4")` levels it to -14 LUFS, and `raw.mp4` is deleted.
- **Blinks:** a random seed per character name; a 3-frame blink every 2 to 5 s.
- **Thumbnail:**
  - the reveal line's speaker, close-up, with the reveal face;
  - on its location;
  - with `thumb` in 150 px white Arial Black with a black outline, top third.

- [ ] **Step 1: Write the failing tests:**
  - `test_spans_start_at_zero_and_keep_gaps`.
  - `test_short_or_silent_line_lasts_min`: a 0.1 s silent wav lasts 0.4 s, and its mouth track is all 0.
  - `test_mouth_track_opens_on_loud`: 0.5 s of silence, then 0.5 s of tone. The first 12 frames are 0 and the last 12
    are 2.
  - `test_shot_plan`: line 1 is a close-up of its speaker; a `fall` line is two-shot; the reveal line has zoom true.
  - `test_caption_wraps_inside_frame`: a 60-character line with a 20-letter word, quotes and an emoji gives at most 3
    lines, each under 1000 px.
  - `test_missing_location_uses_first_then_backdrop`.
  - `test_render_small_skit`: 3 lines, tone wavs, a backdrop with no image. The output is 1080x1920 at 24 fps; its
    duration is within 0.1 s of the spans plus FREEZE when there is a reveal; its loudness is within ±1 of -14; and
    frame 1 contains caption-colored pixels.
- [ ] **Step 2: Run them.** **Expected:** they fail.
- [ ] **Step 3: Implement `skit_video.py`.**
- [ ] **Step 4: Run them again.** **Expected:** `OK 7 tests`. Then render the test scene once for each engine that
  passed Task 1. Each render runs the CLI on the test scene with that engine's voices from `out/voice-trial/<engine>`
  and writes `out/test-scene-<engine>/video.mp4`; one background is drawn and shared. Measure the render time against
  the spec's 2 minutes or less, and screenshot frames at 0 s, at the reveal and at the end.
- [ ] **Step 5: Commit.**
- [ ] **Step 6: User gate.** Send the user the test-scene videos and the timing. The user picks the voice engine, says
  whether the look and hook work, and gives any changes. **Phase B does not start until the user says go.** Record the
  pick as a ledger ruling.

---

## Phase B: shared files. Before each task, ask `yt-shorts-24-7-96` whether its files are free.

### Task 7: Chosen voice engine

**Files:** Modify `voices.py`, `test_voices.py` and `channels/skits/cast.json`, and `requirements.txt` if needed.

- **If the user picked Pocket TTS:** nothing to build; mark the task done.
- **Otherwise:** add `<Name>Engine` with the same `generate()` signature, selected by `SKIT_VOICE_ENGINE` in `.env`
  (default `pocket`). If its torch needs conflict with `.venv`, the engine runs in `.venv-voices` through a subprocess
  helper, `tools/voice_worker.py`, which reads JSON lines and writes wav paths.
- [ ] **Step 1:** Write the failing test `test_engine_selected_by_env`, with the fake engine registered under a name.
- [ ] **Step 2:** Run it. **Expected:** it fails.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run it. **Expected:** it passes. Then make the 6 test lines through `speak()`, and check that they
  match the trial.
- [ ] **Step 5:** Commit.

### Task 8: Channels and job tagging

**Files:**
- Create `channels.py` and `test_channels.py`;
- Modify `pipeline.new_job`, to take `channel: str = "lantern"`;
- Modify `pipeline.caption`: skit jobs get `skit.caption(job)`, which has no "Format:" line;
- Modify `skit.py` to add `caption(job: Path) -> str`, built from `skit.json`: the title, the description, hashtags from
  the tags, and the music credit if any. It has no "Format:" line.

**Interfaces:**

```python
@dataclass(frozen=True)
class Channel:
    key: str; name: str; kind: str; folder: Path; id_env: str     # kind: "shorts" | "skit"
CHANNELS = {"lantern": Channel("lantern", "Lantern Tales", "shorts", ROOT, "YOUTUBE_CHANNEL_ID"),
            "skits": Channel("skits", "Roommate Wars", "skit", ROOT / "channels" / "skits", "SKITS_CHANNEL_ID")}
def job_channel(job: Path) -> Channel        # job/channel.txt; missing or unknown -> lantern
def topics_file(ch: Channel) -> Path         # ch.folder / "topics.txt"
def niche_file(ch: Channel) -> Path          # ch.folder / "niche.txt"
def token_file(ch: Channel) -> Path          # ch.folder / "youtube_token.json"
def suggestions_file(ch: Channel) -> Path    # lantern: JOBS/".suggestions.json"; skits: JOBS/".suggestions-skits.json"
```

- [ ] **Step 1: Write the failing tests:**
  - `test_old_jobs_are_lantern`: a job with no `channel.txt` → lantern.
  - `test_unknown_channel_is_lantern`.
  - `test_new_job_tags_channel`: `new_job("x", channel="skits")` writes `channel.txt` "skits", and the lantern default
    writes no file.
  - `test_paths_per_channel`: lantern paths equal today's root paths.
- [ ] **Step 2:** Run them. **Expected:** they fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run them. **Expected:** they pass, and every existing suite still passes.
- [ ] **Step 5:** Commit.

### Task 9: Runner runs skit jobs

**Files:** Modify `runner.py` and `test_runner.py`; `skit.py`, to add `SKIT_TOPICS_PROMPT` and
`suggest_skit_topics(avoid: list[str], n: int = 5) -> list[str]`; and `test_skit.py`.

**Behavior:**
- **For a skit job, `advance`:**
  - skips `_pick_format` and `format.txt`;
  - drafted: `skit.write_skit` → `skit.json`, then `_promote` to script_ok;
  - script_ok: `skit_video.backgrounds`, while `voices.speak` makes `lines/NN.wav` in a `start()` thread, then
    images_ok;
  - images_ok: `skit_video.render_skit` and `skit_thumbnail`, then rendered.
- **Errors:** they show through `note()` like Lantern's, and Retry resumes at the step that failed.
- **Per channel:** `TOPICS` and `NICHE` become `topics_path(key)` and `niche_path(key)`. `pop_topic` and `suggest` take
  a channel key; skit topics come from a `SKIT_TOPICS_PROMPT` in `skit.py`.
- **Kept:** `jobs()` still lists every job; `resume_all` resumes skit jobs too.

- [ ] **Step 1: Write the failing tests:**
  - `test_skit_job_runs_to_rendered`, with stubbed `write_skit`, `backgrounds`, `speak` and `render_skit`. It reaches
    rendered and never calls `analytics.pick_format`.
  - `test_skit_error_noted_and_retry_resumes`.
  - `test_topics_per_channel`.
- [ ] **Step 2:** Run them. **Expected:** they fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run them. **Expected:** they pass, and every suite passes.
- [ ] **Step 5:** Commit.

### Task 10: Dashboard switch

**Files:** Modify `web.py` and `test_web.py`.

**Behavior:**
- **The switch:** the header shows both channel names. `POST /channel` with `key` sets the cookie
  `channel=<key>; Path=/; SameSite=Lax; HttpOnly` and redirects to `/`. An unknown key is ignored.
- **Following the switch:** home, Up next, Suggest, the niche, New story and Analytics use the selected channel. New
  story calls `new_job(..., channel=key)`.
- **The skit job page shows:**
  - each line as "who: say" with its face and action;
  - the 5 `skit_checks`, with "Rework script" on a failing one, which calls `rework_skit`, then re-voices and
    re-renders;
  - the video, the thumbnail, downloads and Upload to YouTube.
- **Safety:** there is no new JavaScript; the CSP is unchanged; it works at phone width.

- [ ] **Step 1: Write the failing tests:**
  - `test_channel_cookie_switches_home`: only the selected channel's jobs are listed.
  - `test_new_story_tags_selected_channel`.
  - `test_skit_page_shows_lines_and_checks`.
  - `test_unknown_channel_key_ignored`.
- [ ] **Step 2:** Run them. **Expected:** they fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run them. **Expected:** they pass, every suite passes, and phone and desktop screenshots look right.
- [ ] **Step 5:** Commit, then restart the dashboard only if no job is running.

### Task 11: Upload and analytics for each channel

**Files:** Modify `uploader.py`, `analytics.py`, `test_analytics.py`, and a new `test_uploader.py`.

**Behavior:**
- **`upload(job)`:**
  - uses `channels.token_file(job_channel(job))`;
  - for skits: `categoryId "23"`, `selfDeclaredMadeForKids False`, tags from `skit.json`, the code-drawn thumbnail;
  - Lantern's settings are unchanged.
- **`python uploader.py --channel skits`** signs in once and saves that channel's token.
- **Analytics:** `configured_channel(key="lantern")` reads the channel's `id_env`, and `suggest` uses
  `suggestions_file(ch)`.

- [ ] **Step 1: Write the failing tests**, with the YouTube client stubbed:
  - `test_skit_upload_uses_skit_token_and_comedy`;
  - `test_lantern_upload_unchanged`;
  - `test_analytics_channel_per_key`.
- [ ] **Step 2:** Run them. **Expected:** they fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run them. **Expected:** they pass, and every suite passes.
- [ ] **Step 5:** Commit. Then the user creates the channel, adds `SKITS_CHANNEL_ID` to `.env`, runs
  `python uploader.py --channel skits`, and makes the first real Short from the dashboard.
