---
version: 1
slug: "web-py"
primary_target: "web.py"
related_targets: []
---

# Surface brief: Shorts dashboard (web.py)

Scope: home page and job page of the local review dashboard. Mode: Operate.
Audience and task: one solo creator at their PC moving 1-2 jobs a day through script, images, video, posted. Each visit asks "what stage is this at, what is it doing now, what do I press next".
Constraints: no JavaScript (CSP), local assets only, standard web controls, no Pokemon trademarks, sprites or game fonts.
Build path: code-led (no image generation on this machine).

## Direction contract

THESIS: A pipeline dashboard that plays like a GBA-era handheld RPG menu: every job carries an EXP bar through its six stages. It refuses the grey admin table with status pills.

OWN-WORLD: FireRed and LeafGreen palette: fire red #E83820 header and primary actions, leaf green #48A830 progress and success, sunny yellow #F8C838 warnings, pale overworld-grass ground #B8E098 with a 1px dot dither. White dialog panels with a dark slate outer frame and a sky-blue inner frame, dark grey pixel text with a pale drop shadow. Pixelify Sans (OFL, self-hosted). A pixel ▶ cursor marks the focused or hovered control.

STORY: The creator sees every job's stage at a glance, opens the one waiting on them, reads what the machine is doing in a dialog box, and presses the single highlighted action.

FIRST VIEWPORT: A red title bar across the top. Below it on desktop: a left column with the New story dialog (topic field and Start) above the Daily topics dialog; a wider right column with the Jobs panel, one row per job: name, stage label, EXP bar with stage ticks, current step. The job page opens on title, stage, EXP bar, the activity-log dialog with a blinking ▼, then the stage's work area and its action buttons. Phone width stacks everything.

FORM: User-pinned direction, in the user's words: "make the dashboard look good as well pokemon theme gameboy quality" and, asked which screen, "firered and leafgreen gameboy advance". No seed key: concept-seed not run because the user pinned the direction. Signature move: the six-segment EXP bar, with the active segment animating in stepped pixels while a job works.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
