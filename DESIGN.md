---
name: Shorts Studio
description: A local review dashboard for the Shorts pipeline that plays like a GBA-era handheld RPG menu.
colors:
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
    fontFamily: "Pixelify Sans, Segoe UI, sans-serif"
    fontSize: "36px"
    fontWeight: 700
    lineHeight: 1.15
  headline:
    fontFamily: "Pixelify Sans, Segoe UI, sans-serif"
    fontSize: "26px"
    fontWeight: 700
    lineHeight: 1.15
  title:
    fontFamily: "Pixelify Sans, Segoe UI, sans-serif"
    fontSize: "21px"
    fontWeight: 700
    lineHeight: 1.15
  body:
    fontFamily: "Pixelify Sans, Segoe UI, sans-serif"
    fontSize: "18px"
    fontWeight: 400
    lineHeight: 1.5
  body-small:
    fontFamily: "Pixelify Sans, Segoe UI, sans-serif"
    fontSize: "16px"
    fontWeight: 400
    lineHeight: 1.5
  label:
    fontFamily: "Pixelify Sans, Segoe UI, sans-serif"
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
  xl: "24px"
  page-end: "48px"
components:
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
  button-quiet-hover:
    backgroundColor: "{colors.sun-pale}"
    textColor: "{colors.fire-text}"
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
  status-bad:
    backgroundColor: "{colors.ember-wash}"
    textColor: "{colors.fire-text}"
    padding: "1px 6px"
---

# Design System: Shorts Studio

## Overview

**Creative North Star: "The Overworld Menu"**

The dashboard is a pipeline tool dressed as the start menu of a Game Boy Advance-era handheld RPG, the FireRed and LeafGreen era the user chose. It sits on dithered overworld grass. A fire-red title bar runs along the top, and every piece of content lives in a white dialog box with a notched pixel frame. Every job carries a six-segment EXP bar through Script, Scenes, Images, Render, Video and Posted. The game reference shapes the materials only: the copy stays plain and the controls say what they do.

Density is low and deliberate. One creator moves one or two jobs a day, so each screen answers three questions: what stage is this at, what is it doing now, and what do I press next. The job page stacks a nameplate, the EXP dialog, the command menu, the activity log and then the work area, which keeps the next action in the first viewport. There is no JavaScript. All motion is CSS stepped in whole pixels, and every asset (font, frames, cursors, ground tile) is served from the project itself.

The build uses no Pokémon trademarks, names, logos, sprites or game font files. The reference is the era's palette and menu grammar, drawn fresh in SVG.

**Key Characteristics:**
- A dithered grass ground (12px tile) behind everything; content lives only inside framed dialog boxes.
- A nine-slice pixel frame: slate outer line, sky-blue inner line, notched corners, panel-white fill.
- One self-hosted pixel face (Pixelify Sans, 400 and 700) with a 1px pale drop shadow on all text.
- A pixel ▶ cursor marks the default, hovered or focused control, and only one shows at a time.
- The six-segment EXP bar is the signature: green for done, yellow for now, marching yellow while working, red when stopped, grey when rejected.
- Square corners everywhere, with the notch drawn in pixels instead of a radius.

## Colors

A warm handheld palette: fire red for the header and the one action that matters, leaf green for finished work, sun yellow for the current stage, all on pale grass and panel white.

### Primary
- **Fire Red** (fire): the title bar, the primary button (Start, Approve, Approve all images) and the alert-frame stripe. White text on it passes AA.
- **Ember Shadow** (fire-deep): the title bar's 4px bottom ledge, the primary button's notched frame, and the drop shadow under white text on red.
- **Brick Text** (fire-text): red text on light surfaces. Used for "your turn" status, flagged status, the Reject button label and frame, link hover, and the primary button's hover fill.
- **Coral Glint** (fire-pale): the top 30% highlight of a stopped (red) EXP segment.
- **Ember Wash** (ember-wash): the pale pill behind flagged status text.

### Secondary
- **Leaf Green** (leaf): the go button (Retry, Mark posted). It is deep enough to carry white text.
- **Leaf Hover** (leaf-hover): the go button's hover and focus fill.
- **Forest Shadow** (leaf-deep): the go button's notched frame and the shadow under its text.
- **EXP Green** (leaf-bar) with **Leaf Glint** (leaf-glint): completed EXP segments, a 30% glint band over the bright green body.

### Tertiary
- **Sun Yellow** (sun): the current EXP segment and text selection.
- **Pale Sun** (sun-pale): the glint on the current segment, the second stripe of the marching segment, and the hover wash on default buttons and table rows.

### Neutral
- **Slate Frame** (frame): the dialog box's outer pixel line, default button notches, the table header rule, the EXP bar border, image and video borders, and the focus outline.
- **Sky Frame** (sky): the dialog box's inner pixel line, the text-field focus ring and the scrollbar thumb.
- **Panel White** (panel): the dialog fill, default button fill and read-only text fields.
- **Paper White** (paper-white): editable field fill and white text on red or green.
- **Charcoal Ink** (ink): all body text and the ▶ cursor.
- **Soft Ink** (ink-soft): hints, table headers and inactive stage ticks.
- **Parchment Shadow** (ink-shadow): the 1px drop shadow under text and the dotted row dividers.
- **Overworld Grass** (ground) with **Grass Dither** (dither): the page ground, a 6×6 tile at 2× with two dither dots. Dither is also the scrollbar track.
- **EXP Track** (track), **Empty Segment** (segment-empty), **Stop Red** (segment-err), **Rejected Grey** (segment-off): the EXP bar's well, unreached segments, the stopped segment body, and every segment of a rejected job.

### Named Rules
**The Red Means Act Rule.** Fire red as a fill belongs to the title bar and the one primary action per menu. Red text means the creator has to act ("Your turn…") or that something broke. It never decorates.

**The Wash Means Broken Rule.** Flagged status (stalled, error, or an error note) always gets the Ember Wash pill. "Your turn" gets the ▶ cursor and no wash. A failure must never look like a job that is simply waiting.

**The Green Is Earned Rule.** Leaf green shows completed stages, and the go actions that move a job forward again. It is never used for decoration.

## Typography

**Display Font:** Pixelify Sans (falls back to Segoe UI, sans-serif), self-hosted woff2 under the OFL, weights 400 to 700
**Body Font:** Pixelify Sans, the same face

**Character:** One open-licence pixel face does every job. Weight carries the hierarchy, and the 1px pale drop shadow gives the type its handheld look without using a game's font.

### Hierarchy
- **Display** (700, 36px, 1.15; 29px under 860px): the job title on the job page nameplate.
- **Headline** (700, 26px, 1.15): dialog headings (New story, Daily topics, New clips, Jobs, Progress, Script, Video, Clips) and the SHORTS STUDIO wordmark in the title bar (+0.04em tracking, 22px under 640px).
- **Title** (700, 21px, 1.15): scene card headings.
- **Body** (400, 18px, 1.5): the default. Buttons and field labels use it at 700.
- **Body Small** (400, 16px, 1.5): hints, the activity log (tabular numerals; the last line in 700), the "now" column and scene narration.
- **Label** (700, 15px): stage names under job titles and table headers (header in 400 soft ink). Stage ticks under the big EXP bar are 400, and the current stage is 700 in ink. The title bar tagline is 15px.

### Named Rules
**The Pale Shadow Rule.** Text on light surfaces carries `1px 1px 0` Parchment Shadow. Text on red or green fills carries its deep shade (Ember Shadow, Forest Shadow), and the title bar uses a 2px offset. Text fields and selections drop the shadow so typing stays crisp.

**The Six-Step Ramp Rule.** Sizes come from 36, 26, 21, 18, 16 and 15. Do not add sizes in between.

## Layout

The page is a centred column with a maximum width of 1180px, padded 24px 20px 48px. The title bar spans the full width, and its inner row is held to the same 1180px. The home page uses a two-column grid: a left column of `minmax(280px, 360px)` holds New story, Daily topics and New clips, and the Jobs dialog takes the rest, with a 20px gap. Below 860px the columns stack. The job page is a single column of dialogs in a fixed order: nameplate, EXP dialog, command menu, alert (if any), progress log, then the work area. The scene grid auto-fills cards at least 240px wide with an 18px column gap, and images are cropped to 9:16.

The spacing rhythm is 3, 6, 10, 12 and 20px. Dialogs are padded 14px 18px and sit 20px apart. Action rows use a 10px gap.

Below 640px the page padding tightens to 18px 12px 40px and dialogs to 10px 12px. The Jobs table becomes stacked blocks: the header row is hidden, each row is a block separated by a dotted divider, the cells stack, and the EXP bar drops its 150px minimum width.

## Elevation & Depth

There are no blurred shadows. Depth comes from pixel construction: the two-line frame (slate, then sky) lifts each dialog off the grass, the title bar sits on a 4px Ember Shadow bottom border with a 4px lighter red inset stripe above it, and text carries a hard 1–2px drop shadow. Pressed buttons drop 1px (`translateY(1px)`).

### Shadow Vocabulary
- **Glyph shadow** (`text-shadow: 1px 1px 0 #d8d0b8`): all body text.
- **Title glyph shadow** (`text-shadow: 2px 2px 0 #6a1408`): text in the title bar.
- **Title bar ledge** (`border-bottom: 4px solid #6a1408; box-shadow: inset 0 -4px 0 #e8603c`): the title bar only.

### Named Rules
**The Pixel Depth Rule.** Depth is drawn with whole-pixel offsets and frame lines. Blur radius is always 0.

## Shapes

Every corner is square (0px radius). Roundness is drawn as a pixel notch instead. Dialogs use an 8px nine-slice `border-image` frame (24×24 SVG, slice 4) with a 1px stepped corner. Buttons and text fields use a 2px frame cut from a 3×3 SVG whose corner pixels are empty, so each control has a notched corner. Images, video and the EXP bar get a plain 2px Slate Frame border. Every SVG uses `shape-rendering="crispEdges"`.

**The Notch Not Radius Rule.** Never use `border-radius` to soften a corner. Draw the notch in the frame asset.

## Components

### Buttons
Notched, chunky, and labelled with the action itself.
- **Shape:** square, with a 2px notched pixel frame from a 3×3 SVG.
- **Default** (Save, Save topics, Regenerate): Panel White fill, Charcoal Ink 700 text, Slate Frame notches, padding 6px 22px.
- **Primary** (Start, Approve, Approve all images): Fire Red fill, white text with an Ember Shadow glyph shadow, Ember Shadow frame. Hover and focus darken to Brick Text.
- **Go** (Retry, Mark posted): Leaf Green fill, white text, Forest Shadow frame. Hover and focus shift to Leaf Hover.
- **Quiet** (Reject): Panel White fill, Brick Text label and frame.
- **Hover / Focus:** default and quiet buttons wash to Pale Sun. Every button shows the ▶ cursor (7×10, 10px from the left edge): dark on light fills, white with a red shadow on red or green fills. Keyboard focus adds a 3px Slate Frame outline offset 2px. On press the button drops 1px.

### Command Menu (signature)
The job page's action row is its own dialog, placed directly under the EXP dialog. The ▶ cursor rests on the default action (primary or go) without any interaction. When another button is hovered or focused, the resting cursor disappears, so only one ▶ shows at a time. Reject, the final and destructive action, is pushed to the far end of the row with `margin-left: auto`.

### Dialog Box / Alert Box / Nameplate
- **Dialog box:** an 8px nine-slice frame (Slate Frame outer line, Sky Frame inner line, Panel White fill), padded 14px 18px, 20px bottom margin. It holds all content.
- **Alert box:** the same frame recoloured, with Ember Shadow outer, Fire Red inner and a warm white fill (#fffaf0, inside the asset only). It carries job error notes and the "can't show this step" message.
- **Nameplate:** the job page's first dialog. A ◀ "All jobs" back link (a pixel cursor SVG, 22px indent), the job title at Display size, and the job folder name as a hint.

### EXP Bar (signature)
A six-column grid with a 3px gap inside a 2px Slate Frame border, a 2px EXP Track well, 14px tall (22px on the job page), at least 150px wide in the table.
- **Done:** EXP Green body with a top 30% Leaf Glint band.
- **Now** (waiting on the creator): Sun Yellow with a Pale Sun glint.
- **Work** (busy): 6px Sun and Pale Sun stripes that march by `steps(8)` over 0.8s, 3px per step, so the pattern moves and never flickers.
- **Err** (stalled or error): Stop Red body with a Coral Glint band.
- **Off** (rejected): every segment Rejected Grey.
- **Unreached:** Empty Segment.
- **Ticks:** on the job page a matching six-column row of stage names sits under the bar (15px soft ink; the current stage is 700 in ink). The bar carries `role="img"` and an aria-label such as "Stage 3 of 6: Images".

### Progress Log
A Progress dialog with a preformatted log at Body Small, using tabular numerals. The last line is bold, and while the job is busy or waiting on the creator it is followed by a blinking red ▼ (20×12 SVG, `steps(2)` over 1s). A busy job page refreshes itself every 5s with a meta refresh, since there is no script.

### Status Text
- **you:** Brick Text 700, led by a ▶ cursor. Used for "Your turn: review the script".
- **bad:** Brick Text 700 on an Ember Wash pill (1px 6px), wrapped with `box-decoration-break: clone`. Used for failures, stalls and the posting reminder.
- **now:** plain Body Small ink. Used for the current machine step ("Image 3/6 done"), Posted and Rejected.

### Inputs / Fields
- **Style:** Paper White fill, Charcoal Ink with no glyph shadow, a 2px notched Slate Frame, square corners, padding 8px 10px, and a Fire Red caret. Read-only fields use Panel White. Textareas resize vertically only, at line-height 1.45. The placeholder is a warm grey.
- **Focus:** a 3px Sky Frame outline with no offset.
- **Labels:** 700 Body, set above the field with a 6px gap.

### Jobs Table
Full width with collapsed borders. Header cells are soft ink and sit on a 2px Slate Frame rule. Rows are split by 2px dotted Parchment Shadow lines and wash to Pale Sun on hover. Columns are Story (a bold link, then the stage label), Progress (the EXP bar) and Now (status text). Below 640px each row stacks as a block.

### Title Bar
A full-width Fire Red bar with its ledge. On the left is the SHORTS STUDIO wordmark (white, 26px, 700, +0.04em); on the right is the 15px tagline. The row wraps on narrow screens.

## Do's and Don'ts

### Do:
- **Do** put every piece of content inside a framed dialog box on the grass ground. Use the alert frame only for errors.
- **Do** show at most one primary or go action per command menu, keep the ▶ resting on it, and push Reject to the far end.
- **Do** show every job's stage as the six-segment EXP bar, using the done/now/work/err/off states exactly as defined.
- **Do** step all motion with `steps()` (march: 0.8s steps(8); blink: 1s steps(2)) and turn it off under `prefers-reduced-motion: reduce`.
- **Do** draw new ornaments as `crispEdges` SVG from the palette and serve them from `/static/`.
- **Do** keep the pale 1px glyph shadow on text and the deep-shade shadow on red and green fills.

### Don't:
- **Don't** add JavaScript; the CSP blocks it. Use forms, `:has()`, and meta refresh.
- **Don't** load fonts, images or styles from external hosts.
- **Don't** use Pokémon trademarks, names, logos, character sprites or game font files. The FireRed/LeafGreen era is a palette and menu grammar to draw from, not assets to copy.
- **Don't** round corners with `border-radius` or soften depth with blurred shadows.
- **Don't** show a failure in plain red text without the Ember Wash pill, or a waiting job with the wash.
- **Don't** use smooth easing or tweened animation; the world moves in pixel steps.
