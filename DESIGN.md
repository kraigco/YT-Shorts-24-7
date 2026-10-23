---
name: Shorts Studio
description: A local review dashboard for the Shorts pipeline, laid out like a handheld RPG's PC storage box.
colors:
  wall-peach: "#f5d3c9"
  wall-glint: "#fbe6de"
  slate-panel: "#6a7290"
  slate-edge: "#3a3e4e"
  slate-light: "#a4acc4"
  slate-shadow: "#2c3040"
  strip-blue: "#96a0c0"
  title-gold: "#f8e068"
  turn-gold: "#ffe070"
  delete-blush: "#ffd2c4"
  portrait-sky: "#c8e0f8"
  pill-green: "#2f7f28"
  pill-green-deep: "#1a4a14"
  pill-sun: "#8e6804"
  pill-sun-deep: "#4a3604"
  pill-blue: "#2a62b0"
  pill-blue-deep: "#183c70"
  plank-cream: "#f4e6a8"
  plank-olive: "#6e6028"
  bush-green: "#b4e48c"
  box-grass: "#8ccf5c"
  box-grass-dot: "#68a842"
  boxframe-cream: "#f2eab8"
  boxframe-olive: "#7c6c2c"
  box-ink: "#1f4a14"
  list-row: "#f6fbec"
  list-row-edge: "#5a9a3a"
  fire: "#d0301c"
  fire-deep: "#6a1408"
  fire-text: "#b02410"
  fire-pale: "#f8c0b0"
  ember-wash: "#ffe2d8"
  leaf: "#2f7a1f"
  leaf-hover: "#3a9028"
  leaf-deep: "#1a4a10"
  leaf-bar: "#58c838"
  leaf-glint: "#b8f088"
  sun: "#f8c838"
  sun-pale: "#fff4c0"
  sky: "#6890c8"
  frame: "#404858"
  ink: "#383838"
  ink-soft: "#585850"
  ink-shadow: "#d8d0b8"
  panel: "#fcfcf8"
  paper-white: "#ffffff"
  ground: "#b8e098"
  dither: "#a4d080"
  track: "#50584c"
  segment-empty: "#2c3328"
  segment-err: "#e04030"
  segment-off: "#8a8478"
typography:
  display:
    fontFamily: "Pixel Clear, Pixelify Sans, Segoe UI, sans-serif"
    fontSize: "36px"
    fontWeight: 700
    lineHeight: 1.15
  headline:
    fontFamily: "Pixel Clear, Pixelify Sans, Segoe UI, sans-serif"
    fontSize: "26px"
    fontWeight: 700
    lineHeight: 1.15
  box-title:
    fontFamily: "Pixel Clear, Pixelify Sans, Segoe UI, sans-serif"
    fontSize: "26px"
    fontWeight: 700
    lineHeight: 1.15
    letterSpacing: "0.08em"
  title:
    fontFamily: "Pixel Clear, Pixelify Sans, Segoe UI, sans-serif"
    fontSize: "21px"
    fontWeight: 700
    lineHeight: 1.15
  body:
    fontFamily: "Pixel Clear, Pixelify Sans, Segoe UI, sans-serif"
    fontSize: "18px"
    fontWeight: 400
    lineHeight: 1.5
  pill:
    fontFamily: "Pixel Clear, Pixelify Sans, Segoe UI, sans-serif"
    fontSize: "18px"
    fontWeight: 700
    lineHeight: 1.5
    letterSpacing: "0.06em"
  body-small:
    fontFamily: "Pixel Clear, Pixelify Sans, Segoe UI, sans-serif"
    fontSize: "16px"
    fontWeight: 400
    lineHeight: 1.5
  label:
    fontFamily: "Pixel Clear, Pixelify Sans, Segoe UI, sans-serif"
    fontSize: "15px"
    fontWeight: 700
    lineHeight: 1.5
rounded:
  none: "0px"
spacing:
  hair: "3px"
  xs: "6px"
  sm: "10px"
  md: "12px"
  box-y: "14px"
  box-x: "18px"
  lg: "20px"
  column: "22px"
  xl: "24px"
  page-end: "48px"
components:
  pill-green:
    backgroundColor: "{colors.pill-green}"
    textColor: "{colors.paper-white}"
    typography: "{typography.pill}"
    rounded: "{rounded.none}"
    padding: "0 16px"
  pill-sun:
    backgroundColor: "{colors.pill-sun}"
    textColor: "{colors.paper-white}"
    typography: "{typography.pill}"
    rounded: "{rounded.none}"
    padding: "0 16px"
  pill-blue:
    backgroundColor: "{colors.pill-blue}"
    textColor: "{colors.paper-white}"
    typography: "{typography.pill}"
    rounded: "{rounded.none}"
    padding: "0 16px"
  data-panel:
    backgroundColor: "{colors.slate-panel}"
    textColor: "{colors.paper-white}"
    rounded: "{rounded.none}"
    width: "320px"
  title-strip:
    backgroundColor: "{colors.strip-blue}"
    textColor: "{colors.title-gold}"
    typography: "{typography.box-title}"
    height: "40px"
  portrait:
    backgroundColor: "{colors.portrait-sky}"
    size: "200px"
  box-plank:
    backgroundColor: "{colors.bush-green}"
    textColor: "{colors.ink}"
    typography: "{typography.box-title}"
    height: "66px"
  box-arrow:
    width: "44px"
    height: "44px"
  box-body:
    backgroundColor: "{colors.box-grass}"
    rounded: "{rounded.none}"
    padding: "18px 10px 14px"
  tile:
    textColor: "{colors.ink}"
    padding: "16px 4px 6px"
    size: "64px"
  tile-list-row:
    backgroundColor: "{colors.list-row}"
    textColor: "{colors.ink}"
    padding: "8px 10px"
  tip:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.ink}"
    typography: "{typography.body-small}"
    padding: "5px 10px"
    width: "240px"
  button-default:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.none}"
    padding: "6px 22px"
  button-default-hover:
    backgroundColor: "{colors.sun-pale}"
    textColor: "{colors.ink}"
  button-primary:
    backgroundColor: "{colors.fire}"
    textColor: "{colors.paper-white}"
    typography: "{typography.body}"
    rounded: "{rounded.none}"
    padding: "6px 22px"
  button-primary-hover:
    backgroundColor: "{colors.fire-text}"
    textColor: "{colors.paper-white}"
  button-go:
    backgroundColor: "{colors.leaf}"
    textColor: "{colors.paper-white}"
    typography: "{typography.body}"
    rounded: "{rounded.none}"
    padding: "6px 22px"
  button-go-hover:
    backgroundColor: "{colors.leaf-hover}"
    textColor: "{colors.paper-white}"
  button-quiet:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.fire-text}"
    typography: "{typography.body}"
    rounded: "{rounded.none}"
    padding: "6px 22px"
  input-text:
    backgroundColor: "{colors.paper-white}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.none}"
    padding: "8px 10px"
  dialog-box:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.ink}"
    rounded: "{rounded.none}"
    padding: "14px 18px"
  title-bar:
    backgroundColor: "{colors.fire}"
    textColor: "{colors.paper-white}"
    typography: "{typography.headline}"
    padding: "14px 20px 16px"
  exp-bar:
    backgroundColor: "{colors.track}"
    rounded: "{rounded.none}"
    padding: "2px"
    height: "14px"
  exp-bar-big:
    backgroundColor: "{colors.track}"
    height: "22px"
  exp-bar-mini:
    backgroundColor: "{colors.track}"
    padding: "1px"
    width: "66px"
    height: "9px"
  status-bad:
    backgroundColor: "{colors.ember-wash}"
    textColor: "{colors.fire-text}"
    padding: "1px 6px"
---

# Design System: Shorts Studio

## Overview

**Creative North Star: "The PC Storage Box"**

The home page is a handheld RPG's PC storage box, the screen the user pinned with a screenshot. Jobs are the stored items, the job groups are boxes, and the picked item's details fill a slate data panel on the left. The scene has peach patterned wallpaper. Three rounded pixel pills sit top right, and an olive-and-cream plank carries the box name between two stepping arrows. Below it, a cream-framed grass box holds a 6-column grid of tinted pixel icons (a scroll for a story, a clapperboard for clips), each with a mini EXP bar. A bobbing hand points at the picked item. Pressing a pill turns the data panel into a form.

The job pages keep the earlier overworld-menu world: a dithered grass ground, a fire-red title bar, white dialog boxes with notched slate-and-sky frames, a command menu and the six-segment EXP bar. The two worlds share one font, one ink, the EXP bar, the status-text grammar and the button set. The title bar runs across every page, the home page included.

Density stays low: one creator moves one or two jobs a day, and each screen answers what stage a job is at, what it is doing now, and what to press next. There is no JavaScript. Picking, box switching and the form sheets all work through links, `:target` and `:has()`, and all motion is CSS in whole-pixel steps. Every asset is original pixel art served from `/static/`. The game reference shapes materials and layout grammar only; no game's names, sprites, logos or fonts appear.

**Key Characteristics:**
- The home page sits on peach wallpaper (8×8 tile at 16px); job pages sit on dithered grass (12px tile).
- Every frame is a nine-slice `crispEdges` SVG with stepped pixel corners. Nothing uses `border-radius`.
- One composite pixel face, "Pixel Clear", falls back to Pixelify Sans for everything except digits and C/c.
- Box titles use outlined lettering: gold on the slate strip, ink with a white outline on the plank.
- The pointer has two forms: the bobbing hand over the picked tile on home, and the ▶ cursor on buttons on job pages.
- The six-segment EXP bar comes in three sizes: mini on tiles, regular in the panel, big on job pages.

## Colors

Two coordinated palettes share one ink. The home page is warm peach, slate blue, olive cream and grass green, with green, sun and blue pills. The job pages use fire red, leaf green and sun yellow on pale grass and panel white.

### Primary
- **Slate Panel** (slate-panel): the data panel's fill. It carries all panel text in white with a Slate Shadow drop.
- **Slate Edge / Slate Light** (slate-edge, slate-light): the panel frame's outer line and its top-left highlight.
- **Strip Blue** (strip-blue): the wavy title strip across the top of the panel and of each sheet.
- **Title Gold** (title-gold): the strip's uppercase heading, outlined 2px in Charcoal Ink.
- **Fire Red** (fire), **Ember Shadow** (fire-deep), **Brick Text** (fire-text): the title bar, the primary button (Start, Approve, Make clips), red text that means act or broken, and the alert frame.
- **Coral Glint** (fire-pale), **Ember Wash** (ember-wash): the stopped EXP segment's highlight, and the pill behind flagged status text.

### Secondary
- **Pill Green / Sun / Blue** (pill-green, pill-sun, pill-blue) with their deep shades (pill-*-deep): the three home pills (New story, Daily topics, New clips). Each fill is deep enough for white caps. The deep shade draws the pill's outline and the 2px text drop.
- **Leaf Green** (leaf), **Leaf Hover** (leaf-hover), **Forest Shadow** (leaf-deep): the go button (Open, Retry, Mark posted).
- **EXP Green** (leaf-bar) with **Leaf Glint** (leaf-glint): completed EXP segments.

### Tertiary
- **Sun Yellow** (sun), **Pale Sun** (sun-pale): the current EXP segment, its marching stripes, text selection and the hover wash on default buttons.
- **Turn Gold** (turn-gold): "Your turn" text on the slate panel, where Brick Text would not read.
- **Delete Blush** (delete-blush): the Delete disclosure on the slate panel.

### Neutral
- **Wall Peach** (wall-peach) with **Wall Glint** (wall-glint): the home wallpaper tile.
- **Portrait Sky** (portrait-sky): the portrait well behind a pale blue checker, framed in slate and white.
- **Plank Cream / Plank Olive** (plank-cream, plank-olive), **Bush Green** (bush-green): the box plank's frame and its hedge of bushes.
- **Box Grass / Box Grass Dot** (box-grass, box-grass-dot), **Boxframe Cream / Olive** (boxframe-cream, boxframe-olive): the box body's grass tile and its 12px cream frame.
- **Box Ink** (box-ink): "This box is empty." on the grass.
- **List Row / List Row Edge** (list-row, list-row-edge): a job row in the phone list.
- **Charcoal Ink** (ink), **Soft Ink** (ink-soft), **Parchment Shadow** (ink-shadow): body text, hints and the 1px glyph shadow on light surfaces.
- **Slate Frame** (frame), **Sky Frame** (sky), **Panel White** (panel), **Paper White** (paper-white): dialog frames, focus rings, dialog and tip fills, and editable fields.
- **Overworld Grass** (ground), **Grass Dither** (dither): the job-page ground and the scrollbar track.
- **EXP Track** (track), **Empty Segment** (segment-empty), **Stop Red** (segment-err), **Rejected Grey** (segment-off): the EXP bar's well and its segment states.

### Named Rules
**The Red Means Act Rule.** Fire red as a fill belongs to the title bar and the one primary action in a menu or sheet. Red text means the creator has to act or that something broke. It never decorates.

**The Wash Means Broken Rule.** Flagged status (stalled, error or an error note) always gets the Ember Wash pill, and a flagged tile gets the red badge. "Your turn" gets the cursor or the gold badge, never the wash. A failure must never look like a job that is simply waiting.

**The Light On Slate Rule.** On the slate panel, every role shifts to a light tone: white for text and links, Turn Gold for your turn, Delete Blush for Delete. The Ember Wash pill stays as it is and drops its glyph shadow.

## Typography

**Display Font:** Pixel Clear (composite; falls back to Pixelify Sans, Segoe UI, sans-serif)
**Body Font:** the same stack

**Character:** One pixel voice. Pixelify Sans draws 5 like S, 2 like Z and C/c like O/o, so "Pixel Clear" uses `unicode-range` to take only digits (U+30–39), C (U+43) and c (U+63) from two other open-licence pixel faces. VT323 covers weights 400–500 at `size-adjust: 130%`. Jersey 10 covers 600–700 at 115% for digits and C, and unadjusted for c. Everything else falls through to Pixelify Sans (400–700, woff2). `font-synthesis-weight: none` stops the browser from faking bold. All three fonts are self-hosted with their OFL files.

### Hierarchy
- **Display** (700, 36px, 1.15; 29px under 860px): the job title on the job page nameplate.
- **Headline** (700, 26px, 1.15): dialog headings and the SHORTS STUDIO wordmark (+0.04em, 22px under 640px).
- **Box Title** (700, 26px, uppercase, +0.08em): the strip heading (Job data, New story, Daily topics, New clips) and the plank's box name (21px under 720px). The plank's job count is 18px.
- **Title** (700, 21px, 1.15): the picked job's name in the panel, and scene and clip card headings.
- **Body** (400, 18px, 1.5): the default text. Buttons and field labels use it at 700.
- **Pill** (700, 18px, uppercase, +0.06em): pill labels (15px with no tracking under 720px).
- **Body Small** (400, 16px, 1.5): hints, the panel's kind line, the activity log (tabular numerals), the tip's job name (700) and the Close link.
- **Label** (700, 15px): the panel's stage line ("Stage 3 of 6 · Images"), the tip status, EXP ticks (400 except the current one) and Delete.

### Named Rules
**The Clear Glyph Rule.** Text always uses the Pixel Clear stack, so digits and C/c come from a face that draws them unambiguously. Never set Pixelify Sans alone on text that shows numbers.

**The Ramp Rule.** Sizes come from 36, 26, 21, 18, 16 and 15. Only the breakpoint steps (29, 22, 12) are added. Do not add sizes in between.

**The Outlined Title Rule.** Box titles use eight 2px hard text shadows to form a 1-pixel-art outline: gold on ink on the strip, and ink on white on the plank. This outline is reserved for box titles.

## Layout

**Home (the PC box).** A two-column grid, `320px` and `minmax(0, 1fr)`, with areas "data pills" / "data box" and a 14px by 22px gap, inside the 1180px page column under the title bar. The data panel fills the left column. The pills are right-aligned with a 10px by 12px gap. The box section stacks the box bar (44px arrows, the plank and a 10px gap) above the box body (440px minimum height). The tile grid has 6 columns with an 8px row and 4px column gap.
- Under 1060px: the panel narrows to 280px and the tiles drop to 4 columns.
- Under 720px: one column, ordered pills, box, then panel. The pills form a 3-column grid and "Daily" is hidden. The box body padding tightens to 8px 6px. Tiles become full-width list rows that open the job directly (a 48px icon, then name, status and EXP bar). The portrait shrinks to 160px.

**Job pages.** A single 1180px column (padded 24px 20px 48px) of dialogs in a fixed order: nameplate, EXP dialog, command menu, alert, progress log, then the work area. Scene and clip cards auto-fill at least 240px wide with an 18px gap, and media is cropped to 9:16. Under 640px the page padding tightens to 18px 12px 40px and dialogs to 10px 12px.

The spacing rhythm is 3, 6, 10, 12, 14, 18, 20 and 22px.

## Elevation & Depth

There are no blurred shadows. Depth is drawn in pixels. Frames carry a highlight line on top and left and a darker line on bottom and right (the slate panel, pills, plank and box frame). Text carries hard drop shadows. Pills press down 2px and darken, and buttons press down 1px.

### Shadow Vocabulary
- **Glyph** (`text-shadow: 1px 1px 0 #d8d0b8`): text on light surfaces.
- **Glyph on slate** (`text-shadow: 2px 2px 0 #2c3040`): all data panel text.
- **Glyph on pill** (`text-shadow: 2px 2px 0` plus the pill's deep shade): pill labels.
- **Glyph on fire / leaf** (`1px 1px 0 #6a1408` or `#1a4a10`): button text. The title bar uses `2px 2px 0 #6a1408`.
- **Outline** (eight 2px offsets, blur 0): box titles only.
- **Tip ring** (`border: 2px solid #404858; box-shadow: inset 0 0 0 2px #6890c8`): the tip bubble, the dialog frame in miniature.
- **Title bar ledge** (`border-bottom: 4px solid #6a1408; box-shadow: inset 0 -4px 0 #e8603c`).

### Named Rules
**The Pixel Depth Rule.** Every shadow has a blur radius of 0 and whole-pixel offsets.

## Shapes

Every corner is square in CSS (0px radius). Rounding is drawn into the frame asset as stepped pixels:
- Pills: 12×12 SVG, slice 4, 8px wide.
- Panel and plank: 12×12, 8px.
- Box body: 12×12, 12px.
- Portrait: slice 3, 6px.
- Picked slot: 8×8, 2px corner cut, 4px, a translucent white fill inside a white ring.
- Dialogs: 24×24, slice 4, 8px.
- Buttons and fields: a 3×3 notch, 2px.

Every SVG uses `shape-rendering="crispEdges"`. Icons are 16×16 `<symbol>`s in `icons.svg`, tinted through `--a`/`--b` from six hue pairs (red, green, blue, gold, violet, teal) chosen by hashing the job name.

**The Drawn Corner Rule.** Never use `border-radius` to round anything. Draw the step into the nine-slice asset.

## Components

### Pills (home actions)
Chunky rounded pixel lozenges with white caps.
- **Shape:** a nine-slice pill frame: deep-shade outline, a light top band, the fill body.
- **Variants:** green (New story), sun (Daily topics), blue (New clips). Each opens its sheet in the data panel through `href="#id"`.
- **Hover / Focus:** `filter: brightness(1.12)`, with the global 3px Slate Frame focus outline.
- **Pressed / Open:** shifted down 2px with `brightness(0.92)`. It stays pressed while its sheet is the `:target`.

### Box Bar
- **Arrows:** 44px cells holding an 18×28 white pixel arrow outlined in slate. Each links to the previous or next box (All jobs, Your turn, Working, Posted, Rejected, then wrapping round). They nudge 3px outward on a `steps(2)` 1s loop.
- **Plank:** 66px tall (56px on phones), a cream-and-olive frame over Bush Green with a hedge of bushes along the bottom edge. The box name is in Box Title style with an 18px count, and it links to the current view to refresh it.

### Box Body and Tiles (signature)
- **Box body:** a cream-and-olive 12px frame around a 32px grass tile.
- **Tile:** a 64px tinted icon above a mini EXP bar (66×9, 1px frame and gap). On hover or focus the icon lifts 3px. A 3px white inset outline marks focus.
- **Picked:** the slot frame plus the hand pointer (32×34). The hand sits 24px above the slot and bobs 3px on `steps(2)` 0.8s. It stops under reduced motion. The picked link carries `aria-current`.
- **Badges:** a 16×18 pixel badge at the icon's top right. The gold badge means your turn; the red badge means failed or stalled.
- **Rejected:** a greyscale icon at 60% opacity.
- **Tip:** off-screen until the tile is hovered or focused. It then appears below the tile (so the plank stays readable): a Panel White bubble, 240px maximum, holding the job name (16px 700) and status (15px, using the status-text grammar, without the cursor).
- **Phone:** each tile becomes a List Row (2px List Row Edge border) that opens the job page. The tip is laid out inline.

### Data Panel (signature)
- **Frame:** a 320px slate nine-slice panel, white text with a Slate Shadow.
- **Card:** the title strip ("Job data"), a 200px portrait (checker well, slate-and-white frame, 160px icon), then the info block with 16px side padding:
  - the name as a Title link
  - the kind line ("/Story · date")
  - the stage line
  - a regular EXP bar
  - the status line
  - actions: Open as the go button, then Delete as a `<details>` two-step disclosure, hidden while the job is busy
- **Sheets:** New story, Daily topics and New clips are forms with the same strip. While a sheet is the `:target` (or `.open` after a server error), the card hides and the sheet takes over the panel. Each sheet ends with a Close link back to the current view.

### Buttons (shared)
- **Shape:** square, with a 2px notched pixel frame. Padding 6px 22px, 700 Body.
- **Default** (Save topics, Suggest 5 topics, Regenerate, Save): Panel White fill, Charcoal Ink text.
- **Primary** (Start, Make clips, Approve, Approve all images): Fire Red fill, white text, Ember Shadow frame. Hover and focus darken to Brick Text.
- **Go** (Open, Retry, Mark posted): Leaf Green fill, white text, Forest Shadow frame. Hover and focus shift to Leaf Hover.
- **Quiet** (Reject, Drop, Yes, delete): Brick Text label and frame.
- **Hover / Focus:** a 7×10 ▶ cursor appears 10px from the left edge, dark on light fills and white on red or green. Light fills also wash to Pale Sun. Focus adds a 3px Slate Frame outline offset 2px. Pressed buttons drop 1px.

### Command Menu (job pages)
The action row is its own dialog under the EXP dialog. The ▶ cursor rests on the default primary or go action, and only one cursor shows at a time (`:has()`). Reject and Delete are pushed to the far end.

### Dialog Box / Alert / Nameplate (job pages)
- **Dialog:** an 8px slate-and-sky nine-slice frame on Panel White, padded 14px 18px, with a 20px gap below.
- **Alert:** the same frame in Ember Shadow and Fire Red on warm white. Used only for errors.
- **Nameplate:** a ◀ All jobs back link, the Display title and the folder name as a hint.

### EXP Bar (shared signature)
A six-column grid with a 3px gap, a 2px Slate Frame border and a 2px EXP Track well. Sizes: 14px tall (panel), 22px (job page, with a tick row of stage names) and mini (tiles).

| State | Look |
|---|---|
| Done | EXP Green with a 30% glint |
| Now | Sun with a Pale Sun glint |
| Work | Sun and Pale Sun stripes marching `steps(8)` over 0.8s |
| Err | Stop Red with a Coral Glint band |
| Off (rejected) | All segments Rejected Grey |
| Unreached | Empty Segment |

Every bar carries `role="img"` and an aria-label such as "Stage 3 of 6: Images".

### Status Text (shared)
- **you:** Brick Text 700 led by the ▶ cursor. On the slate panel it uses Turn Gold and a light cursor.
- **bad:** Brick Text 700 on the Ember Wash pill (1px 6px, `box-decoration-break: clone`).
- **now:** plain text.

### Inputs / Fields
- **Style:** Paper White, no glyph shadow, a 2px notched Slate Frame, padding 8px 10px, a Fire Red caret. Read-only fields use Panel White. Textareas resize vertically only.
- **Focus:** a 3px Sky Frame outline with no offset.
- **Labels:** 700 Body above the field, with a 12px gap above a label that follows a field.

### Progress Log (job pages)
A 16px log in tabular numerals. The last line is bold. While the job is busy or waiting on the creator, a red ▼ blinks after the last line (`steps(2)`, 1s). Busy pages refresh with a 5s meta refresh.

## Do's and Don'ts

### Do:
- **Do** put home content in the PC box grammar: data panel left, pills top right, plank with arrows, then the grass box of tiles. Put job-page content in framed dialog boxes on the grass ground.
- **Do** open new home forms as `:target` sheets inside the data panel, with the strip header and a Close link, and show the matching pill pressed.
- **Do** show every job's stage as the six-segment EXP bar (mini, regular or big) using the defined done, now, work, err and off states.
- **Do** mark a waiting tile with the gold badge and a broken one with the red badge, and keep the tip status in the same you/bad/now grammar.
- **Do** step all motion with `steps()` (march 0.8s steps(8), bob 0.8s steps(2), nudge 1s steps(2), blink 1s steps(2)), with 3px travel, and stop it under `prefers-reduced-motion: reduce`.
- **Do** draw new ornaments, frames and icons as original `crispEdges` SVG in this palette, served from `/static/`.
- **Do** set all text in the Pixel Clear stack with `font-synthesis-weight: none`.

### Don't:
- **Don't** add JavaScript; the CSP blocks it. Use links, forms, `:target`, `:has()`, `<details>` and meta refresh.
- **Don't** load fonts, images or styles from external hosts. The server stays on 127.0.0.1 only.
- **Don't** use Nintendo or Pokémon names, trademarks, logos, character sprites or game font files. The handheld-RPG era is a material and layout reference, drawn fresh.
- **Don't** round corners with `border-radius` or soften depth with blurred shadows.
- **Don't** show a failure in plain red text without the Ember Wash pill or red badge, or put the wash on a job that is only waiting.
- **Don't** use tweened or eased animation; the world moves in pixel steps.
- **Don't** reintroduce the admin jobs table on the home page; jobs are stored items in a box.
