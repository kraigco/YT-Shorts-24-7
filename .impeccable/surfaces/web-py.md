---
version: 1
slug: "web-py"
primary_target: "web.py"
related_targets: []
---

# Surface brief: Shorts dashboard (web.py)

Scope: home page and job page of the local review dashboard. Mode: Operate.
Audience and task: one solo creator at their Windows PC moving 1-2 jobs a day through script, images, video, posted, plus clip jobs. Each visit asks "what needs me, what is running, what do I press next".
Constraints: no JavaScript (CSP), local assets only, standard web controls. Replaces the pixel PC-box look at the user's request ("I don't like the UI... much better settings of everything" = layout).
Build path: code-led.

## Direction contract

THESIS: The home is a review board in the channel's own night colours: who acts next (Your turn, Working, Done) is readable at a glance, with each job's real first scene as its thumbnail. It refuses both the admin table and a game costume.

OWN-WORLD: Deep teal-black ground (#0d1719) with two teal surface steps and 1px teal borders. Warm amber (#f2a43a) appears only where the creator acts: Your turn, primary buttons, the next topic. Cyan marks running work, green marks posted, coral marks stopped. Segoe UI throughout; the wordmark is tracked Georgia caps beside a small lantern mark, echoing the channel banner. Radii are 8-12px, with no glow and no glass.

STORY: The creator opens the dashboard, sees the amber count on Your turn, opens the top card, approves, and leaves. A new story starts from one input; tomorrow's topic and its viral % sit in the rail.

FIRST VIEWPORT: Desktop: a slim header. On the left, a New story bar sits over a three-column board (Your turn | Working | Done), with cards showing a 54x96 scene thumbnail, title, status, a six-step track and meta. On the right, a 340px rail holds the Up next queue with %, Suggest, and New clips. Job page: a back link, the title, then one progress card (stepper, status line, actions), then the work (script, scenes, video, clips), then the activity log. Phone: everything stacks; the rail goes last.

FORM: User-pinned "Clean studio" (structured question, 2026-10-24); concept-seed not run because the user pinned the direction. Signature move: the six-step stage track on every card and on the job page. It is amber where you act, sweeps cyan while a step runs, and turns coral when stopped.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
