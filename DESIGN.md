---
name: Shorts Studio
description: A local review board for the Shorts pipeline, in the Lantern Tales channel's night colours.
colors:
  ground: "#0d1719"
  rail: "#0a1315"
  surface: "#132225"
  raised: "#182b2f"
  hover: "#1f363b"
  line: "#24393d"
  line-strong: "#34504f"
  line-hover: "#46686a"
  done: "#5f8580"
  text: "#e9efe9"
  muted: "#a3b5b0"
  faint: "#8fa39e"
  amber: "#f2a43a"
  amber-hi: "#ffbe5c"
  amber-ink: "#241503"
  amber-soft: "rgba(242, 164, 58, 0.13)"
  cyan: "#5fd0cc"
  cyan-dim: "#2c6967"
  green: "#7fcf9b"
  red: "#f07a68"
  red-soft: "rgba(240, 122, 104, 0.12)"
  lantern-cream: "#f4e6c8"
typography:
  wordmark:
    fontFamily: "Georgia, Times New Roman, serif"
    fontSize: "15px"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: "0.16em"
  headline:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "28px"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "-0.01em"
  status:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "18px"
    fontWeight: 600
    lineHeight: 1.25
  title:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "17px"
    fontWeight: 600
    lineHeight: 1.25
  lane:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "16px"
    fontWeight: 600
    lineHeight: 1.25
  card-title:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 600
    lineHeight: 1.25
  body:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "16px"
    fontWeight: 400
    lineHeight: 1.5
  script:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "17px"
    fontWeight: 400
    lineHeight: 1.65
  label:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 600
    lineHeight: 1.5
  meta:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "13px"
    fontWeight: 400
    lineHeight: 1.5
    fontFeature: "tnum"
  log:
    fontFamily: "Cascadia Mono, Consolas, monospace"
    fontSize: "13px"
    fontWeight: 400
    lineHeight: 1.7
rounded:
  thumb: "6px"
  control: "8px"
  card: "10px"
  panel: "12px"
  pill: "99px"
spacing:
  xs: "6px"
  sm: "10px"
  md: "12px"
  lg: "16px"
  xl: "24px"
components:
  button:
    backgroundColor: "{colors.raised}"
    textColor: "{colors.text}"
    rounded: "{rounded.control}"
    padding: "0 16px"
    height: "40px"
  button-hover:
    backgroundColor: "{colors.hover}"
  button-primary:
    backgroundColor: "{colors.amber}"
    textColor: "{colors.amber-ink}"
    rounded: "{rounded.control}"
    padding: "0 16px"
    height: "40px"
  button-primary-hover:
    backgroundColor: "{colors.amber-hi}"
  button-quiet:
    backgroundColor: "transparent"
    textColor: "{colors.red}"
    rounded: "{rounded.control}"
    padding: "0 16px"
    height: "40px"
  button-quiet-hover:
    backgroundColor: "{colors.red-soft}"
  input:
    backgroundColor: "{colors.rail}"
    textColor: "{colors.text}"
    rounded: "{rounded.control}"
    padding: "9px 12px"
  panel:
    backgroundColor: "{colors.surface}"
    rounded: "{rounded.panel}"
    padding: "18px"
  job-card:
    backgroundColor: "{colors.raised}"
    textColor: "{colors.text}"
    rounded: "{rounded.card}"
    padding: "10px"
  job-card-hover:
    backgroundColor: "{colors.hover}"
  count:
    backgroundColor: "{colors.raised}"
    textColor: "{colors.muted}"
    rounded: "{rounded.pill}"
    padding: "2px 8px"
  count-on:
    backgroundColor: "{colors.amber}"
    textColor: "{colors.amber-ink}"
  header:
    backgroundColor: "{colors.rail}"
    padding: "14px 24px"
---

# Design System: Shorts Studio

## Overview

**Creative North Star: "The Lantern-Lit Review Board"**

A dark creator studio in the Lantern Tales channel's own colours: deep teal-black ground, two teal surface steps, 1px teal rules, and one warm amber that burns only where the creator has to act. The scene is dark because the creator reviews video at their PC; the dashboard should recede around the scene thumbnails, the stage tracks and the player.

The home is a board, not a table and not a game. Three lanes (Your turn, Working, Done) answer "what needs me, what is running" at a glance; each job card carries its own first scene as a 9:16 thumbnail. A rail beside the board holds planning: the Up next topic queue with its viral %, Suggest, and New clips. The job page is one progress card holding the next action, then the work, then the log. Density is moderate: 10px between cards, 16-24px between regions, everything a single click.

The system is plain HTML forms with no JavaScript. Disclosure is native `<details>`; motion is limited to one running-state sweep and 0.15s colour transitions. The retired handheld-RPG pixel world (pixel fonts, crisp-edge SVG frames, grass and peach wallpaper) is gone and stays gone.

**Key Characteristics:**
- Teal-black ground with tonal surface steps; depth by tone and 1px lines, never shadow.
- Amber means "you act here"; cyan running, green posted, coral stopped.
- Segoe UI for the interface; the wordmark is the banner's own Georgia Bold caps.
- The six-step stage track is the signature, repeated on every card and on the job page.
- Gently rounded (8-12px), flat, no glow, no glass.

## Colors

A deep teal night with one warm lamp: cool neutrals carry everything, and colour is reserved for state.

### Primary
- **Lantern Amber** (amber): the creator's turn. Used only on the Your turn count, primary and go buttons, the first Up next topic (its soft wash, "Starts next" line and score), the focus ring, the input caret and text selection. Text on amber is **Amber Ink** (amber-ink). **Amber Glow** (amber-hi) is its hover and the link hover. **Amber Wash** (amber-soft) tints the next topic row, the input focus ring and the notice box.

### Secondary (state colours)
- **Running Cyan** (cyan): work in progress. State text in the Working lane and the sweeping segment of the stage track, whose dark end is **Deep Cyan** (cyan-dim).
- **Posted Green** (green): finished. A posted job's whole track turns green.
- **Stop Coral** (red): stopped, failed or destructive. Stopped-state text and track segment, Reject, Drop, Delete, and the alert box. **Coral Wash** (red-soft) backs alerts and the quiet button's hover.

### Neutral
- **Night Teal** (ground): the page.
- **Deep Rail** (rail): the header bar, input fields, empty thumbnail tiles and media backing; the darkest step, so fields read as wells.
- **Panel Teal** (surface): panels, the New story bar, read-only fields.
- **Card Teal** (raised): job cards, default buttons, the neutral count pill.
- **Hover Teal** (hover): card and button hover.
- **Hairline** (line) and **Firm Line** (line-strong): 1px borders and rules; line-strong also outlines controls and fills empty track segments. **Line Hover** (line-hover) is the control border on hover.
- **Spent Teal** (done): completed track segments, deliberately quieter than any state colour.
- **Pale Mist** (text), **Sage** (muted), **Faint Sage** (faint): primary text, secondary text and hints, then meta lines, placeholders and empty states.
- **Lantern Cream** (lantern-cream): the wordmark and the lantern mark's outline only.

### Named Rules
**The One Lamp Rule.** Amber marks the single place the creator acts next. It never decorates, never marks running work, and in the Up next queue only the first topic's score is amber; scores from the second topic on are Sage.

**The State Has One Colour Rule.** Cyan is running, green is posted, coral is stopped, amber is your turn. A job's state text, track and step labels always share one of these four, chosen by the same tone function; a stopped or error-noted job never reads as merely waiting.

## Typography

**Body Font:** Segoe UI Variable Text (with Segoe UI, system-ui, sans-serif)
**Wordmark Font:** Georgia Bold (with Times New Roman, serif)
**Mono Font:** Cascadia Mono (with Consolas, monospace)

**Character:** The interface speaks in the creator's own Windows UI face, so it feels like a native studio tool; the only serif is the wordmark, and the only mono is machine output.

**Wordmark provenance:** "Shorts Studio" is set in Georgia Bold, uppercase, tracked 0.16em, in Lantern Cream beside the lantern mark. This is the channel banner's own lettering: the banner's title was composited with `C:\Windows\Fonts\georgiab.ttf` (Georgia Bold) by a banner script on 2026-10-24. It is a brand asset carried over, not a substitute display face, and it is used nowhere else.

### Hierarchy
- **Headline** (600, 28px, 1.25, -0.01em; 24px under 640px): the job page title.
- **Status** (600, 18px; 17px under 640px): the job's one status line in the progress card, in its state colour.
- **Title** (600, 17px, 1.25): panel headings (Up next, New clips, Script, Activity).
- **Lane** (600, 16px): the three board lane headings; also the New story label.
- **Card title** (600, 15px, 1.25): job card and scene/clip card headings. Buttons are 600 at 15px.
- **Body** (400, 16px, 1.5): default text and fields.
- **Script** (400, 17px, 1.65): the script editor, measured at 72ch.
- **Label** (600, 14px, Sage): field labels, the Delete and fold summaries, the back link. State lines and hints are 14px regular.
- **Meta** (400, 13px, Faint Sage): card meta lines, counts, queue numbers, step names; numerals tabular. The "Starts next" line is 12px 600 amber.
- **Log** (400, 13px, 1.7, Cascadia Mono): the activity log; the latest line is Pale Mist 600.

### Named Rules
**The One Serif Rule.** Georgia appears only in the wordmark, because it is the banner's lettering. Headings, numbers and labels stay in Segoe UI.

**The Data Gets Mono Rule.** Monospace is for timestamped machine output (the activity log) and nothing else.

## Layout

The page is a 1440px max container with 24px gutters (16px under 640px) under a full-width header bar. Home is a two-column studio grid: the board (fluid) and a 340px rail, 24px apart. The board is three equal lanes 16px apart; each lane is a heading row with a count, a 1px rule under it, and a card stack with 10px gaps. The New story bar sits above the board, 20px clear of it. The job page narrows to 1180px and stacks its regions 18px apart.

Responsive behaviour, from the CSS:
- **≤1360px:** the rail narrows to 300px.
- **≤1180px:** the studio grid collapses to one column and the rail moves under the board, its two panels side by side.
- **≤900px:** the board becomes one lane per row; the script editor stacks with the word count below.
- **≤720px:** the rail panels and the watch panel stack; the video caps at 70vh.
- **≤640px:** header and page padding drop to 16px, the "Local" note hides, the New story bar wraps to full-width rows, the headline drops to 24px, step names to 11px.

Spacing rhythm: 6, 10, 12, 16, 24px, with 14px as the gap between a field and the next label or action row, and 18px panel padding.

## Elevation & Depth

Flat. There are no drop shadows anywhere. Depth is tonal: the rail and fields are darkest, then the ground, then panels, then cards, then hover. Every container edge is a 1px line. The only `box-shadow` is the input focus ring (0 0 0 3px Amber Wash), which is a focus treatment, not elevation.

### Named Rules
**The Tone Not Shadow Rule.** Lift a surface by stepping it one tone lighter and giving it a 1px line, never by shadow, glow or blur.

## Shapes

Gently rounded and consistent: 8px on buttons, inputs, queue rows and media inside cards; 10px on job cards, alerts, notices and the video; 12px on panels and the New story bar. Thumbnails are 6px, track segments 2-3px, and the count is a full pill. Board lanes are not boxed: a lane is a heading over a 1px rule, never a bordered container. Media keeps a 9:16 portrait aspect. Disclosure chevrons are drawn with CSS borders, and icons are 20px stroked SVG (1.75 stroke, round caps) from an inline sprite.

## Components

### Buttons
Solid, quiet and plainly named for their action.
- **Shape:** gently rounded (8px), 40px minimum height, 0 16px padding, 15px 600 text, optional icon at 8px gap.
- **Default:** Card Teal fill, Firm Line border, Pale Mist text. Hover steps to Hover Teal with Line Hover border; press nudges down 1px.
- **Primary / Go:** Lantern Amber fill and border with Amber Ink text (Approve, Start story, Make clips, Mark posted, Retry). Hover to Amber Glow.
- **Quiet:** transparent with Stop Coral text and a 45% coral border (Reject, Drop, Yes delete). Hover adds Coral Wash and a full coral border. In the progress card the Reject form is pushed to the right end of the action row.
- **Focus:** a 2px amber outline at 2px offset, shared by every focusable element.

### Inputs / Fields
- **Style:** Deep Rail well, 1px Firm Line border, 8px radius, 9px 12px padding, amber caret. Labels sit above in 14px 600 Sage.
- **Hover / Focus:** border to Line Hover on hover; on focus the outline is replaced by an amber border and a 3px Amber Wash ring.
- **Read-only:** Panel Teal fill (post title and caption fields to copy from).

### Cards / Containers
- **Panel:** Panel Teal, 1px Hairline, 12px radius, 18px padding. Holds rail sections, the progress card, scene and clip cards, the watch panel and the activity log.
- **Alert:** Coral Wash, 40% coral border, pale coral text, 10px radius. **Notice:** Amber Wash, 35% amber border, pale amber text, 14px; carries the before-posting disclosure reminder.

### Navigation
- **Header bar:** Deep Rail with a Hairline bottom rule; the lantern mark (24px, cream outline, amber flame) and the Georgia wordmark at left link home; "Local · only this PC can open it" in 13px Faint Sage at right.
- **Back link:** chevron icon plus "All jobs", 14px 600 Sage, 32px tall.

### Job Card
The board's unit. Card Teal, 1px Hairline, 10px radius, Hover Teal on hover. The whole card is a link laid out as a 54px column and a body, 12px apart, 10px padded: a 54x96 first-scene thumbnail (or a Deep Rail tile with the story or clip icon), the title, a state line in its tone colour clamped to three lines, the six-segment track, and a meta line ("Story · Oct 24 · Images 3/6"). A quiet Delete sits below, aligned to the body, as a `<details>` whose summary is Faint Sage and turns coral on hover or open; opening it shows a one-line warning and the quiet "Yes, delete". Rejected cards dim and greyscale the thumbnail.

### Board Lanes and Rejected Fold
Each lane heading is 16px 600 with a count pill; the Your turn count turns amber when it is non-zero. Empty lanes show a sentence in Faint Sage saying what lands there. Rejected jobs collect under the Done lane in a fold: a 14px Sage summary with a CSS chevron and count, opening to the same card stack.

### Rail
- **New story bar:** a panel-toned bar holding the label, the input and the primary Start story button on one line.
- **Up next:** a numbered list (counter in 13px Faint Sage); each row has the title, a Sage hook and the % score at right. The first row is washed in Amber Wash with the "Starts next, at 09:00" line and an amber score. "Edit list" is an underlined summary opening the topics textarea; "Suggest 5 topics" is a default button.
- **New clips:** a panel that is itself a `<details>`, its summary a heading plus hint with a chevron at right; opens to the inbox path, Video and Layout selects, rules and caption fields, and Make clips.

### Job Page
Back link, then the title with a meta line, then the progress card: the six-step stepper, the status line in its tone colour, a Retry hint when stalled, and the action row (primary first, Reject pushed right, Delete last). Then the work: the script editor (72ch column, `field-sizing: content`, min 16em, word count "aim for 130–160" beside it), the scene or clip grid (auto-fill 230px columns, 9:16 media, prompt textarea and Regenerate per scene; dropped clips struck through), or the watch panel (video up to 360px wide beside the title, caption and notice). The activity log panel closes the page. While busy the page refreshes every 5s.

### Stage Track (signature)
Six equal segments for the pipeline's six steps (Script, Scenes, Images, Render, Video, Posted; Source, Transcribe, Pick, Cut, Clips, Posted for clips). On cards each segment is 4px tall with 3px gaps; on the job page each step is a 6px bar above its 13px name. Completed segments are Spent Teal, future ones Firm Line. The current segment is amber at your step, coral when stopped, and a cyan sweep while running (a Deep Cyan to Running Cyan gradient at 300% width, background-position animated over 1.6s linear, disabled under reduced motion). A posted job's track is all green; a rejected one is all Hairline. The track carries an accessible label ("Step 3 of 6: Images").

## Do's and Don'ts

### Do:
- **Do** keep amber for the creator's next action only: the Your turn count, primary/go buttons, the next topic and its score, focus and selection.
- **Do** colour every job state through the same four tones (amber you, cyan running, green posted, coral stopped) on its text, track and stepper together.
- **Do** build depth from the teal surface steps and 1px lines.
- **Do** use native `<details>` for disclosure and confirmation (Delete, Edit list, New clips, Rejected); there is no JavaScript.
- **Do** use radii between 8px and 12px for controls and containers.
- **Do** give every button a label that names its action.
- **Do** switch off the sweep and all transitions under `prefers-reduced-motion`.

### Don't:
- **Don't** load fonts, images or scripts from any external host; the dashboard serves only from 127.0.0.1 and the system fonts above.
- **Don't** bring back a game theme: no pixel fonts, crisp-edge frames, sprites or wallpaper.
- **Don't** use glow, glass, blur or drop shadows.
- **Don't** box the board lanes; a lane is a heading over a rule.
- **Don't** use Georgia anywhere but the wordmark.
- **Don't** mark running work or decoration in amber.
