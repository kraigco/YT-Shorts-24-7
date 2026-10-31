# Long-form episodes for both channels: design

Date: 2026-10-31. Status: approved in chat, section by section. Built after the implementation plan.

## What the user asked for

- "can we do that but in long form for both niche? so we can create with episodes", "instead of shorts since we
  already have". The model is the viral stickman survival series ("Zombie Outbreak Ep. 6 (Day 121)"): one
  consistent stickman hero, second-person narration, "DAY 48" title cards, AI cartoon scenes and episode
  thumbnails. The tutorial used Vizard, a paid tool; we build the same thing free.
- Their choices:
  - Shorts: episodes plus 2-3 Shorts cut from each one. Then, "as long as we still have the shorts of
    roomwars and legends": every original Shorts flow stays exactly as it is, and episodes are added beside
    them.
  - Lantern Tales: "Survive the legend".
  - Roommate Wars: "Prank War" seasons.
  - Engine: one episode engine with a code-drawn hero.
- "as long as you do not make mistake", "proceed if you are confident it is right for YT": every stage is
  checked, and the first episode of each channel is test-rendered and looked at before it goes live.

Standing rules that still apply:
- $0 cost: Gemini free tier, Cloudflare free tier then the local GPU, local voices.
- Uploads only through the dashboard's button, never automatic.
- Content rules: hook within seconds, keep viewers curious, the picture matches the words, end with a
  subscribe ask.
- Advertiser-friendly.
- A dashboard restart kills renders, so check for running jobs first.

## Season and episode

- A season is one story arc of 6-8 episodes on one channel. It lives in
  `channels/<key>/seasons/<slug>/season.json` (Lantern: `seasons/<slug>/` at the repo root, like its other
  files) and holds:
  - `title`, e.g. "Survive the Mothman";
  - `premise`;
  - `episodes_planned` (6-8);
  - `hero`, the cast keys on screen (Lantern: the "you" stickman; Roommate Wars: the cast.json names);
  - `creature`: Lantern only, its fixed physical description, used in every insert prompt;
  - `source`: Lantern only, the legend's Wikipedia article title, whose text the scripts must follow;
  - `locations`, `{name: background prompt}`, which grows as episodes add places;
  - `arc`, one line per planned episode;
  - `episodes`, one entry per made episode: `{n, job, day_range, summary}`, where the summary is 2-3
    sentences written after the script is approved and fed to the next episode;
  - `playlist_id`, set on the first upload.
- An episode is a job folder like today's, with `channel.txt` and an `episode.json` marker
  (`{season, n}`). It follows the existing statuses (drafted, script_ok, images_ok, rendered, done,
  rejected): it lands in Your turn for review, and posting stays manual.
- New season: Gemini proposes 3 premises from the channel niche, this week's trending searches and the
  cached rival comments (`pipeline.asked_block`). The user picks one and Gemini writes the season file.
  Lantern premises must name a legend with its own Wikipedia article (checked with
  `pipeline.wikipedia_titles`).
- Make next episode: available while `len(episodes) < episodes_planned`. The last episode closes the arc.

## Episode script (8-10 min, about 1,300-1,500 spoken words)

- Beats:
  - cold open (0-10 s): the episode's most dangerous or strangest moment, told mid-action, outcome withheld;
  - title card ("SURVIVE THE MOTHMAN · EP. 3 · DAY 9");
  - 4-6 chapters of about 90 s, each opening on a "DAY N" card and ending on a small cliffhanger;
  - a final cliffhanger setting up the next episode;
  - a closing line asking viewers to subscribe and watch the next episode, never "follow".
- Lantern: second-person narration ("Day 9. The calls stopped at midnight."), with lines shaped
  `{say, do, face, show, where}` for the hero's acting.
  - Real facts come only from the season's article.
  - Invented survival drama is framed as "you" living the legend, never stated as history.
  - Advertiser-safe: no gore or on-screen deaths; `pipeline.AD_RISK` words are flagged.
- Roommate Wars: dialogue lines in today's skit line format (`who, say, face, tone, do, sfx, where, show,
  reveal`), about 120-160 lines, grouped into chapters.
  - Each chapter has its own prank reveal and opens with a one-line narrator card ("Prank War, Day 12.").
- Episode checks follow `skit.skit_checks`' shape: (passed, message) pairs with one Fix all.
  - a hook within 10 s, with a shocked, scared or angry face and motion on the first line;
  - a cliffhanger in every chapter (the chapter's last line asks or withholds);
  - it refers back to the last episode (its summary's names or places), except episode 1;
  - spoken words in the 8-10 min range at the voices' measured rate;
  - a subscribe and next-episode ask at the end;
  - no `AD_RISK` words;
  - Lantern: the named facts match the article (the existing `pipeline.fact_check`, fed the article text).
- Each episode must be a different story beat, never the same template with names swapped: YouTube's
  inauthentic-content policy demonetizes mass-produced repetition. The prompt varies the cold-open shape
  (the existing `HOOKS` list idea) and forbids reusing a previous episode's cold open.

## Pictures and render

- `skit_video` gains a landscape profile: frame size, caption band, stickman scale and camera framing come
  from a profile instead of the module constants.
  - Vertical (1080x1920) stays the default and is unchanged for the Shorts.
  - Landscape is 1920x1080 at 24 fps.
- The Lantern hero is a new `stickman` character, "You": a beanie and a lantern, in a muted coat colour. The
  narrator speaks; his mouth stays shut, and he acts out each line's `do` and `face`.
- AI images come through the existing drawing path (Cloudflare free, then the local GPU):
  - Backgrounds are the season's `locations`, drawn once per season at 16:9 and cached under the season
    folder. Each episode adds 2-3 new places at most.
  - Inserts are 6-10 per episode (the creature, a clue, a prank prop). Lantern creature prompts always
    include the season's `creature` text.
  - The existing Gemini image check runs on every new image.
- Motion graphics: a new `episode_motion.py` page through `motion.render`:
  - DAY and chapter cards in each channel's style;
  - subtitles at the bottom, smaller than the Shorts captions;
  - an end screen with a subscribe button and a "Next: Ep. N" card, held for the last 15 s.
  - It falls back to plain burned captions if HyperFrames fails, as today.
- Sound:
  - Chatterbox voices per character; Lantern's narrator is one steady voice, chosen once per channel.
  - The music bed changes mood per chapter.
  - Existing sound effects.
- Budget per episode on this PC: about 1.5-2 h (images about 15 min, voices 20-30 min, frames about 10 min,
  HyperFrames about 60 min). It runs in the background, one job at a time, holding the existing
  locks.

## Shorts from each episode

- After the episode renders, Gemini picks 2-3 moments of 30-45 s from the script. Each starts on a hook line
  and ends before its answer.
- Because every line's timing is known, each moment is re-drawn vertically with the same renderer from its
  lines, never cropped from the wide video. The Short ends on a 2 s card: "Full episode: <season> Ep. N".
- Each moment becomes a normal Shorts job on the same channel, using the Shorts title rules (`#shorts
  #viralshorts` plus 2 keywords). Once the episode is posted, its link is added to the Short's description.

## Posting

- Same Upload to YouTube button, never automatic.
  - Title: two strong keywords first, then the episode, e.g. "Survive the Mothman Ep. 3: Day 9 | The Calls
    Stopped at Midnight"; no `#shorts`; at most 100 characters.
  - Description: 2-3 sentences, then chapters from the real chapter start times (first at 00:00, at least
    3, each at least 10 s long, as YouTube requires for chapters), the credits, and a comment question.
  - Thumbnail: 1280x720, drawn in code, with the hero, the danger and a big "DAY N" or "EP. N" badge.
  - Category as today: Comedy for Roommate Wars, Entertainment for Lantern. Not made for kids; the
    altered-or-synthetic label stays on.
  - Playlist: the first upload creates the season's playlist (`playlists.insert`) and every episode is
    added to it (`playlistItems.insert`).
- YouTube's API can't set end screens. The video carries its own "Next episode" card, and the dashboard
  shows the one-click "Import from video" step for Studio.
- Quota: an upload costs about 1,600 of the free 10,000 daily units, shared by both channels (one Google
  Cloud project), so there are about 6 uploads a day across episodes and Shorts. The upload error already
  reports a quota hit, and the video stays postable.

## Dashboard

- A Series panel on each channel's home rail.
  - With no season: New season, showing 3 premises to pick from.
  - With a season: its name, "Ep. 3 of 8 · Day 9", the story so far (the last summary) and Make next
    episode.
- The episode's job page shows its chapters, the episode checks and the Shorts made from it.
- Original Shorts stay untouched on both channels: Up next, Suggest, Find best, Start now, Start all and the
  weekly GitHub batch all keep working as today. The Series panel sits beside them on the rail.

## Testing and rollout

- Each new module ships with its own tests, in the repo's plain-script style:
  - season file parse and validate;
  - episode script parse and checks;
  - landscape profile layout (figures stay inside the frame, captions inside the band);
  - moment picking and the vertical re-draw timing;
  - the episode title, description and chapters;
  - playlist calls, against a stubbed API;
  - the Series panel routes.
  - All existing suites stay green.
- Before going live, one episode per channel is rendered end to end on a copy. Its frames are checked
  against this spec: hook, cards, hero consistency, the creature matching its description, subtitles,
  end screen and chapter times. Fixes come before the dashboard is restarted on the new code.

## Out of scope

- End screens and cards through the API (not supported by YouTube).
- Automatic posting.
- Paid tools or APIs.
- Translations, dubbing and multi-language audio.
- Animating the AI backgrounds beyond the existing camera moves.
