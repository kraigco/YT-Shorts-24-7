"""Local review dashboard for the Shorts pipeline at http://127.0.0.1:<DASHBOARD_PORT>/.

Server-rendered HTML forms that POST and then redirect; no JavaScript. Every action goes through runner,
and slow steps run in background threads.
"""
import errno
import hashlib
import html
import mimetypes
import os
import re
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import clips
import pipeline as p
import runner

JOB_NAME = re.compile(r"[0-9a-z-]+")
STATIC = p.ROOT / "static"
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("image/svg+xml", ".svg")
# Checked before any filesystem call: no "..", "\", ":" or leading "/", so never a UNC path that leaks the NTLM hash.
FILE_PATH = re.compile(r"[\w-]+(/[\w-]+)*\.\w+", re.ASCII)
RANGE = re.compile(r"bytes=(\d+)-(\d*)")
CHUNK = 256 * 1024
MAX_BODY = 1_000_000  # forms are a script or a topic list, a few KB
REMINDER = ("Before posting: YouTube → Altered content = Yes. Instagram/Facebook → AI info on. "
            "Keep the voice credit line.")
CLIP_REMINDER = ("Before posting: turn on Paid promotion (YouTube) or Branded content / #ad (Instagram, TikTok), "
                 "follow the campaign's rules, then submit each post link to the campaign.")
STALE_TOPICS = ("The daily run took a topic since you opened this page — your text is below; "
                "check it and save again.")
NEXT_STATUS = {"approve_script": "script_ok", "approve_images": "images_ok", "repick": "clipping",
               "posted": "done", "reject": "rejected"}
# No scripts at all, and no framing, so another site can't overlay the buttons (clickjacking).
CSP = "default-src 'self'; style-src 'unsafe-inline'; script-src 'none'; frame-ancestors 'none'"
CSS = """
@font-face { font-family: "Pixelify Sans"; src: url(/static/pixelify-sans.woff2) format("woff2");
             font-weight: 400 700; font-display: swap; }
:root {
  --ink: #383838; --ink-soft: #585850; --ink-shadow: #d8d0b8;
  --ground: #b8e098; --dither: #a4d080; --panel: #fcfcf8; --fire-text: #b02410; --frame: #404858; --sky: #6890c8; --sky-pale: #c8e0f8;
  --fire: #d0301c; --fire-deep: #6a1408; --fire-pale: #f8c0b0;
  --leaf: #2f7a1f; --leaf-bar: #58c838; --leaf-glint: #b8f088; --track: #50584c;
  --sun: #f8c838; --sun-pale: #fff4c0; --sun-deep: #8a6000;
}
* { box-sizing: border-box; }
html { min-height: 100%; background: var(--ground) url(/static/grass.svg) 0 0 / 12px 12px; }
body { margin: 0; color: var(--ink); font: 400 18px/1.5 "Pixelify Sans", "Segoe UI", sans-serif;
       text-shadow: 1px 1px 0 var(--ink-shadow); }
::selection { background: var(--sun); color: var(--ink); text-shadow: none; }
:focus-visible { outline: 3px solid var(--frame); outline-offset: 2px; }
a { color: var(--ink); text-decoration-thickness: 2px; text-underline-offset: 4px; }
a:hover { color: var(--fire-text); }
h1, h2, h3 { font-weight: 700; line-height: 1.15; margin: 0 0 10px; text-wrap: balance; }
h1 { font-size: 36px; } h2 { font-size: 26px; } h3 { font-size: 21px; }
p { margin: 0 0 12px; }
.bar { background: var(--fire); border-bottom: 4px solid var(--fire-deep);
       box-shadow: inset 0 -4px 0 #e8603c; color: #fff; text-shadow: 2px 2px 0 var(--fire-deep); }
.bar-in { max-width: 1180px; margin: 0 auto; padding: 14px 20px 16px; display: flex;
          align-items: baseline; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
.bar a { color: #fff; text-decoration: none; font-size: 26px; font-weight: 700; letter-spacing: 0.04em; }
.bar small { font-size: 15px; opacity: 0.9; }
.wrap { max-width: 1180px; margin: 0 auto; padding: 24px 20px 48px; }
.box { border-style: solid; border-width: 8px; border-image: url(/static/frame.svg) 4 fill / 8px stretch;
       padding: 14px 18px; margin: 0 0 20px; min-width: 0; }
.alert { border-image-source: url(/static/frame-alert.svg); }
.home { display: grid; grid-template-columns: minmax(280px, 360px) minmax(0, 1fr); gap: 20px; align-items: start; }
@media (max-width: 860px) { .home { grid-template-columns: minmax(0, 1fr); } h1 { font-size: 29px; } }
.hint { color: var(--ink-soft); font-size: 16px; }
label { display: block; font-weight: 700; margin-bottom: 6px; }
input[type=text], textarea, select { width: 100%; font: inherit; color: var(--ink); background: #fff; text-shadow: none;
       border: 2px solid transparent; border-image: url(/static/btn.svg) 1 / 2px stretch; background-clip: padding-box;
       border-radius: 0; padding: 8px 10px; caret-color: var(--fire); }
textarea { resize: vertical; line-height: 1.45; }
textarea[readonly], input[readonly] { background: var(--panel); }
input[type=text]:focus, textarea:focus, select:focus { outline: 3px solid var(--sky); outline-offset: 0; }
:is(input, textarea, select) + label { margin-top: 12px; }
::placeholder { color: #6a655c; }
.actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 12px; align-items: center; }
form.inline { display: inline; }
button { font: inherit; font-weight: 700; color: var(--ink); text-shadow: 1px 1px 0 var(--ink-shadow);
         background: var(--panel) no-repeat 10px 50% / 7px 10px; background-clip: padding-box;
         border: 2px solid transparent; border-image: url(/static/btn.svg) 1 / 2px stretch; border-radius: 0;
         padding: 6px 22px; cursor: pointer; }
button:hover, button:focus-visible { background-color: var(--sun-pale); background-image: url(/static/cursor.svg); }
button:active { transform: translateY(1px); }
button.primary { background-color: var(--fire); color: #fff; border-image-source: url(/static/btn-fire.svg);
                 text-shadow: 1px 1px 0 var(--fire-deep); }
button.primary:hover, button.primary:focus-visible { background-color: #b02410;
                 background-image: url(/static/cursor-light.svg); }
button.go { background-color: var(--leaf); color: #fff; border-image-source: url(/static/btn-leaf.svg);
            text-shadow: 1px 1px 0 #1a4a10; }
button.go:hover, button.go:focus-visible { background-color: #3a9028; background-image: url(/static/cursor-light.svg); }
button.quiet { color: var(--fire-text); border-image-source: url(/static/btn-quiet.svg); }
.menu .actions { margin-top: 0; }
.menu button.primary, .menu button.go { background-image: url(/static/cursor-light.svg); }  /* the ▶ rests on the default */
.menu:has(button:hover, button:focus-visible) :is(button.primary, button.go):not(:hover, :focus-visible) {
  background-image: none; }  /* one cursor at a time */
.menu .actions form:has(> button.quiet) { margin-left: auto; }  /* Reject is final: keep it away from the default */
table { border-collapse: collapse; width: 100%; }
th { text-align: left; font-size: 15px; color: var(--ink-soft); padding: 4px 8px 8px; border-bottom: 2px solid var(--frame); }
td { padding: 10px 8px; border-bottom: 2px dotted #d8d0b8; vertical-align: top; }
tr:last-child td { border-bottom: 0; }
tbody tr:hover { background: var(--sun-pale); }
td.name a { font-weight: 700; word-break: break-word; }
.stage { font-size: 15px; font-weight: 700; margin-top: 4px; }
.now { font-size: 16px; }
.you { color: var(--fire-text); font-weight: 700; }
.you::before { content: ""; display: inline-block; width: 7px; height: 10px; margin-right: 8px;
               background: url(/static/cursor.svg) no-repeat center / 7px 10px; }
.bad { color: var(--fire-text); font-weight: 700; background: #ffe2d8; padding: 1px 6px;
       -webkit-box-decoration-break: clone; box-decoration-break: clone; }
.exp { display: grid; grid-template-columns: repeat(6, 1fr); gap: 3px; height: 14px; padding: 2px;
       background: var(--track); border: 2px solid var(--frame); border-radius: 0; min-width: 150px; }
.exp i.err { background: linear-gradient(var(--fire-pale) 0 30%, #e04030 30%); }
.exp i { display: block; background: #2c3328; }
.exp i.done { background: linear-gradient(var(--leaf-glint) 0 30%, var(--leaf-bar) 30%); }
.exp i.now { background: linear-gradient(var(--sun-pale) 0 30%, var(--sun) 30%); }
.exp i.work { background: repeating-linear-gradient(90deg, var(--sun) 0 6px, var(--sun-pale) 6px 12px);
              background-size: 24px 100%; animation: march 0.8s steps(8) infinite; }  /* 3px steps: travels, never flips */
.exp.off i { background: #8a8478; }
.exp.big { height: 22px; }
.ticks { display: grid; grid-template-columns: repeat(6, 1fr); gap: 3px; font-size: 15px; color: var(--ink-soft);
         margin: 6px 0 0; padding: 0 4px; }
.ticks .cur { color: var(--ink); font-weight: 700; }
@keyframes march { to { background-position: 24px 0; } }
.log { font: inherit; font-size: 16px; white-space: pre-wrap; margin: 0; font-variant-numeric: tabular-nums; }
@media (max-width: 640px) {
  .wrap { padding: 18px 12px 40px; } .box { padding: 10px 12px; } .bar a { font-size: 22px; }
  table, tbody, tr, td { display: block; } thead { display: none; }
  tr { padding: 12px 0; border-bottom: 2px dotted #d8d0b8; } tr:last-child { border-bottom: 0; }
  td { padding: 4px 0; border: 0; } .exp { min-width: 0; }
  .ticks { font-size: 12px; } .ticks span { overflow: hidden; text-overflow: clip; }
}
.log .last { font-weight: 700; }
.more { display: inline-block; width: 20px; height: 12px; margin-left: 6px; vertical-align: middle;
        background: url(/static/next.svg) no-repeat center / 20px 12px; animation: blink 1s steps(2) infinite; }
@keyframes blink { 50% { opacity: 0; } }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 0 18px; }
.grid .box { display: flex; flex-direction: column; gap: 8px; margin-bottom: 18px; }
.grid img { width: 100%; aspect-ratio: 9 / 16; object-fit: cover; border: 2px solid var(--frame); border-radius: 0;
            background: var(--track); image-rendering: auto; }
.grid p { margin: 0; font-size: 16px; }
.grid video { width: 100%; max-height: none; aspect-ratio: 9 / 16; margin: 0; }
.grid .dropped h3 { text-decoration: line-through; color: var(--ink-soft); }
video { display: block; max-width: 100%; max-height: 72vh; margin: 0 auto 12px; border: 2px solid var(--frame);
        border-radius: 0; background: #000; }
.plate h1 { margin: 8px 0 4px; } .plate .hint { margin: 0; }
.back { display: inline-block; padding-left: 22px; background: url(/static/cursor-left.svg)
        no-repeat 0 50% / 7px 10px; }
.empty { color: var(--ink-soft); padding: 18px 0; }
.path { overflow-wrap: anywhere; }
.del { margin-top: 6px; font-size: 15px; }
.del summary { display: inline-block; list-style: none; cursor: pointer; color: var(--fire-text);
               text-decoration: underline; text-decoration-thickness: 2px; text-underline-offset: 4px; }
.del summary::-webkit-details-marker { display: none; }
.del form { margin-top: 6px; } .del p { margin: 0 0 8px; font-size: 15px; }
::-webkit-scrollbar { width: 14px; height: 14px; }
::-webkit-scrollbar-track { background: var(--dither); }
::-webkit-scrollbar-thumb { background: var(--sky); border: 3px solid var(--dither); border-radius: 3px; }
@media (prefers-reduced-motion: reduce) { .exp i.work, .more { animation: none; } }
"""


def esc(text: object) -> str:
    return html.escape(str(text))


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def find_job(name: str) -> Path | None:
    """The job folder named in a URL, or None for a bad name or a folder that isn't a job."""
    job = p.JOBS / name
    return job if JOB_NAME.fullmatch(name) and (job / "status").is_file() else None


def next_step(job: Path) -> str:
    try:
        return p.next_action(job)
    except Exception as e:  # a corrupt scenes.json must not take down the job list
        return f"error: {e}"


STAGES = ("Script", "Scenes", "Images", "Render", "Video", "Posted")
CLIP_STAGES = ("Source", "Transcribe", "Pick", "Cut", "Clips", "Posted")
YOUR_TURN = {"drafted": "Your turn: review the script", "script_ok": "Your turn: review the images",
             "rendered": "Your turn: watch it and post", "clips_ready": "Your turn: watch the clips and post"}


def stages(job: Path) -> tuple[str, ...]:
    return CLIP_STAGES if clips.is_clip(job) else STAGES


def page(body: str, refresh: int = 0) -> str:
    meta = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Shorts Studio</title>'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">{meta}<style>{CSS}</style></head>'
            '<body><header class="bar"><div class="bar-in"><a href="/">SHORTS STUDIO</a>'
            f'<small>Local dashboard, only this PC can open it</small></div></header><main class="wrap">{body}</main>'
            "</body></html>")


def button(job: Path, action: str, label: str, kind: str = "") -> str:
    cls = f' class="{kind}"' if kind else ""
    return f'<form class="inline" method="post" action="/job/{job.name}/{action}"><button{cls}>{label}</button></form>'


def video(job: Path) -> str:
    return f'<video controls src="/files/{job.name}/video.mp4"></video>' if (job / "video.mp4").exists() else ""


def current_step(job: Path) -> str:
    """Latest progress line without its timestamp, e.g. 'Image 3/8 done'."""
    lines = runner.read_log(job, 1)
    return lines[0].split("  ", 1)[-1] if lines else ""


def fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def stage(job: Path) -> tuple[int, str]:
    """(current stage 0-5, 6 once posted, -1 if rejected; state: busy, you, stalled, done, rejected or error)."""
    status, action = p.get_status(job), next_step(job)
    if status in ("done", "rejected"):
        return (6, "done") if status == "done" else (-1, "rejected")
    index = {"drafted": 0, "images_ok": 3, "rendered": 4, "clips_ready": 4}.get(status)
    if index is None:  # script_ok and clipping: the next step says where it is
        index = {"make_scenes": 1, "transcribe": 1, "pick_moments": 2, "cut_clips": 3}.get(action, 2)
    if runner.is_busy(job):
        return index, "busy"
    if action.startswith("error"):
        return index, "error"
    waiting = action.startswith("await") and (index > 0 or (job / "script.txt").exists())
    return index, "you" if waiting else "stalled"


def status_text(job: Path) -> str:
    """One line saying what the job is doing or waiting for."""
    index, state = stage(job)
    note = runner.read_note(job)
    if state == "busy":
        return current_step(job) or "working…"
    if note:
        return note
    return {"you": YOUR_TURN.get(p.get_status(job), ""), "done": "Posted", "rejected": "Rejected",
            "stalled": "Stopped. Open it and press Retry.", "error": next_step(job)}[state]


def flagged(job: Path, state: str) -> bool:
    """Stopped, broken or carrying an error note: must never look like a job that is simply waiting."""
    return state in ("stalled", "error") or (state != "busy" and bool(runner.read_note(job)))


def text_class(job: Path, state: str) -> str:
    return "bad" if flagged(job, state) else "you" if state == "you" else "now"


def exp_bar(job: Path, big: bool = False) -> str:
    """The pipeline as an EXP bar: green is done, yellow is now (marching while it works), red is stopped."""
    index, state = stage(job)
    now = "work" if state == "busy" else "err" if flagged(job, state) else "now"
    segs = "".join(f'<i class="{"done" if i < index else now if i == index else ""}"></i>' for i in range(6))
    label = "Rejected" if index < 0 else "Posted" if index > 5 else f"Stage {index + 1} of 6: {stages(job)[index]}"
    cls = "exp" + (" big" if big else "") + (" off" if index < 0 else "")
    return f'<div class="{cls}" role="img" aria-label="{label}">{segs}</div>'


def home(unsaved: str | None = None, clip_error: str = "", topics_error: str = "") -> str:
    """unsaved: topics text that wasn't saved because topics.txt changed after the form was loaded."""
    topics = read(runner.TOPICS)
    stale = "" if unsaved is None else f'<p class="bad">{esc(STALE_TOPICS)}</p>'
    if topics_error:
        stale += f'<p class="bad">{esc(topics_error)}</p>'
    rows = []
    for j in runner.jobs()[::-1]:
        index, state = stage(j)
        label = "Rejected" if index < 0 else "Posted" if index > 5 else stages(j)[index]
        delete = ""
        if runner.allowed("delete", p.get_status(j)) and state != "busy":  # <details>: a second click confirms
            what = "including the source video" if clips.is_clip(j) else "including the video"
            delete = (f'<details class="del"><summary>Delete</summary><form method="post" action="/job/{j.name}/delete">'
                      f'<p class="hint">Removes the job and all its files, {what}. This can\'t be undone.</p>'
                      '<button class="quiet">Yes, delete</button></form></details>')
        rows.append(f'<tr><td class="name"><a href="/job/{esc(j.name)}">{esc(read(j / "topic.txt") or j.name)}</a>'
                    f'<div class="stage">{label}</div>{delete}</td><td>{exp_bar(j)}</td>'
                    f'<td class="now"><span class="{text_class(j, state)}">{esc(status_text(j))}</span></td></tr>')
    table = ("<table><thead><tr><th>Job</th><th>Progress</th><th>Now</th></tr></thead>"
             f"<tbody>{''.join(rows)}</tbody></table>" if rows
             else '<p class="empty">Nothing yet. Start a story or clips on the left.</p>')
    daily = esc(os.environ.get("DAILY_TIME") or "09:00")
    return page(  # no auto-refresh on home: it would wipe half-typed input
        '<div class="home"><div>'
        '<form class="box" method="post" action="/new"><h2>New story</h2><label for="topic">Topic</label>'
        '<input id="topic" type="text" name="topic" required placeholder="A legend, a mystery, a strange true story">'
        '<div class="actions"><button class="primary">Start</button></div></form>'
        '<form class="box" method="post" action="/topics"><h2>Daily topics</h2>'
        f'<p class="hint">One per line. Each day at {daily} the first one starts by itself.</p>{stale}'
        f'<input type="hidden" name="version" value="{fingerprint(topics)}">'
        f'<textarea name="topics" rows="8" aria-label="Daily topics">{esc(topics if unsaved is None else unsaved)}</textarea>'
        '<div class="actions"><button>Save topics</button>'
        '<button formaction="/topics/suggest">Suggest 5 topics</button></div>'
        '<p class="hint" style="margin:8px 0 0">Suggest asks Gemini for fresh true stories; it takes a few seconds.</p>'
        f'</form>{clip_form(clip_error)}</div>'
        f'<section class="box"><h2>Jobs <a class="hint" href="/">refresh</a></h2>{table}</section></div>')


def clip_form(error: str = "") -> str:
    """Clip mode starts from a video the user dropped into the inbox folder, never from a typed path or URL."""
    files = clips.inbox_files()
    where = (f'<p class="hint">Only footage a clipping campaign gave you. Put the video file in '
             f'<b class="path">{esc(clips.INBOX)}</b>, then <a href="/">refresh</a>.</p>')
    if error:
        where += f'<p class="bad">{esc(error)}</p>'
    if not files:
        return f'<div class="box"><h2>New clips</h2>{where}</div>'
    options = "".join(f'<option value="{esc(f)}">{esc(f)}</option>' for f in files)
    return ('<form class="box" method="post" action="/clips"><h2>New clips</h2>' + where +
            f'<label for="source">Video</label><select id="source" name="source">{options}</select>'
            '<label for="layout">Layout</label><select id="layout" name="layout">'
            '<option value="fit">Whole frame on a blurred background</option>'
            '<option value="fill">Fill the screen (crops the sides)</option></select>'
            '<label for="rules">Campaign rules (optional)</label>'
            '<textarea id="rules" name="rules" rows="3" placeholder="What to clip, what is banned"></textarea>'
            '<label for="extra">Add to every caption (optional)</label>'
            '<input id="extra" type="text" name="extra" placeholder="#ad @creator">'
            '<div class="actions"><button class="primary">Make clips</button></div></form>')


def scene_grid(job: Path) -> str:
    images = {i.stem: i for i in p.scene_images(job)}
    cards = []
    for n, scene in enumerate(p._scenes(job)["scenes"], 1):
        img = images.get(f"{n:02d}")
        pic = (f'<img src="/files/{job.name}/scenes/{esc(img.name)}?v={img.stat().st_mtime_ns}" alt="Scene {n}">'
               if img else "")
        cards.append(f'<div class="box">{pic}<h3>Scene {n}</h3><p>{esc(scene["narration"])}</p>'
                     f'<form method="post" action="/job/{job.name}/regen"><input type="hidden" name="n" value="{n}">'
                     f'<label for="prompt{n}">Image prompt</label>'
                     f'<textarea id="prompt{n}" name="prompt" rows="5">{esc(scene["image_prompt"])}</textarea>'
                     '<div class="actions"><button>Regenerate</button></div></form></div>')
    return f'<div class="grid">{"".join(cards)}</div>'


def clip_grid(job: Path, review: bool) -> str:
    """Each clip with its caption. review adds Drop/Restore; otherwise dropped clips are left out."""
    cards = []
    for n, c in enumerate(clips.moments(job), 1):
        dropped = bool(c.get("dropped"))
        if dropped and not review:
            continue
        path = clips.clip_path(job, c)
        if dropped:
            body = '<p class="hint">Dropped: you won\'t post this one.</p>'
        else:
            body = (f'<video controls preload="metadata" src="/files/{job.name}/clips/{path.name}'
                    f'?v={path.stat().st_mtime_ns}"></video>' if path.exists() else '<p class="bad">Clip file missing</p>')
            body += (f'<label for="title{n}">Title</label>'
                     f'<input id="title{n}" type="text" readonly value="{esc(c["hook"])}">'
                     f'<label for="cap{n}">Caption</label>'
                     f'<textarea id="cap{n}" readonly rows="5">{esc(clips.caption(job, n))}</textarea>')
        label = "<button>Restore</button>" if dropped else '<button class="quiet">Drop</button>'
        toggle = (f'<form method="post" action="/job/{job.name}/drop"><input type="hidden" name="n" value="{n}">'
                  f'<div class="actions">{label}</div></form>') if review else ""
        cards.append(f'<div class="box{" dropped" if dropped else ""}">'
                     f'<h3>Clip {n} · {clips.mmss(c["start"])}–{clips.mmss(c["end"])}</h3>{body}{toggle}</div>')
    return f'<div class="grid clips">{"".join(cards)}</div>'


def job_page(job: Path) -> str:
    """Nameplate, stage dialog, then the command menu, so the next action is always in the first viewport."""
    status, note = p.get_status(job), runner.read_note(job)
    busy, lines = runner.is_busy(job), runner.read_log(job)
    index, state = stage(job)
    ticks = "".join(f'<span class="cur">{s}</span>' if i == index else f"<span>{s}</span>"
                    for i, s in enumerate(stages(job)))
    line = esc(status_text(job))
    if busy:
        since = int(time.time() - (job / "log.txt").stat().st_mtime) if lines else 0
        line = f"Working: {esc(current_step(job) or 'starting…')} ({since} s)"
        if runner.cancelled(job):
            line = f"Stopping: finishing the current step first… ({since} s)"
    head = [f'<div class="box plate"><a class="back" href="/">All jobs</a>'
            f'<h1>{esc(read(job / "topic.txt") or job.name)}</h1><p class="hint">{esc(job.name)}</p></div>',
            f'<div class="box">{exp_bar(job, big=True)}<div class="ticks">{ticks}</div>'
            f'<p class="{text_class(job, state)}" style="margin:10px 0 0">{line}</p></div>']
    tail = [f'<div class="box alert">{esc(note)}</div>'] if note else []
    if lines:
        shown = [esc(l) for l in lines]
        more = '<span class="more"></span>' if busy or state == "you" else ""
        shown[-1] = f'<span class="last">{shown[-1]}</span>{more}'
        tail.append(f'<div class="box"><h2>Progress</h2><pre class="log">{chr(10).join(shown)}</pre></div>')
    if busy:
        stop = "" if runner.cancelled(job) else button(job, "cancel", "Cancel")
        menu = [f'<div class="box menu"><div class="actions">{stop}</div></div>'] if stop else []
        return page("".join(head + menu + tail), refresh=5)
    actions, work = [], []
    try:
        if runner.stalled(job):
            actions.append(button(job, "retry", "Retry", "go"))
        if status == "drafted" and (job / "script.txt").exists():
            work.append(f'<form id="script" class="box" method="post" action="/job/{job.name}/approve_script">'
                        '<h2>Script</h2><p class="hint">Edit it freely. Approve sends it on to scene planning.</p>'
                        f'<textarea name="script" rows="14" aria-label="Script">{esc(read(job / "script.txt"))}</textarea>'
                        '</form>')
            actions[:0] = ['<button class="primary" form="script">Approve</button>',
                           f'<button form="script" formaction="/job/{job.name}/save_script">Save</button>']
        elif status == "script_ok" and next_step(job) == "await_images":
            work.append(scene_grid(job))
            actions.insert(0, button(job, "approve_images", "Approve all images", "primary"))
        elif status == "rendered":
            work.append(f'<div class="box"><h2>Video</h2>{video(job)}<label for="title">Title</label>'
                        f'<input id="title" type="text" readonly value="{esc(p.post_title(job))}">'
                        '<label for="caption">Caption</label>'
                        f'<textarea id="caption" readonly rows="6">{esc(p.caption(job))}</textarea>'
                        f'<p class="bad" style="margin:12px 0 0">{esc(REMINDER)}</p></div>')
            actions.insert(0, button(job, "posted", "Mark posted", "go"))
        elif status == "clips_ready":
            work += ['<div class="box"><h2>Clips</h2><p class="hint">Watch each one and drop the weak ones. '
                     'Pick again asks Gemini for new moments.</p>'
                     f'<p class="bad" style="margin:0">{esc(CLIP_REMINDER)}</p></div>', clip_grid(job, review=True)]
            actions[:0] = [button(job, "posted", "Mark posted", "go"), button(job, "repick", "Pick again")]
        elif status == "done" and (job / "moments.json").exists():
            work.append(clip_grid(job, review=False))
        elif status in ("done", "rejected") and (job / "video.mp4").exists():
            work.append(f'<div class="box">{video(job)}</div>')
    except Exception as e:  # e.g. a corrupt scenes.json: say why, and keep Reject reachable
        work = [f'<div class="box alert">Can\'t show this step: {esc(repr(e))}</div>']
        actions = [button(job, "retry", "Retry", "go")]
    if runner.allowed("reject", status):
        actions.append(button(job, "reject", "Reject", "quiet"))
    menu = [f'<div class="box menu"><div class="actions">{"".join(actions)}</div></div>'] if actions else []
    return page("".join(head + menu + tail + work))


def act(job: Path, action: str, form: dict[str, str]) -> None:
    """Apply one button press. Stale or double submits (the status already moved on) do nothing,
    and so does anything but Cancel or Reject while a step runs: advance couldn't claim the job, so it would stall."""
    if action == "cancel":
        runner.cancel(job)
        return
    if action != "reject" and runner.is_busy(job):
        return
    if action == "retry":
        if runner.stalled(job):
            runner.start(runner.advance, job)
        return
    if not runner.allowed(action, p.get_status(job)):
        return
    if action in ("approve_script", "save_script"):
        script = form.get("script", "").strip()
        if not script:  # a blanked textarea must not wipe the script
            return
        (job / "script.txt").write_text(script, encoding="utf-8")
    if action == "regen":
        n = form.get("n", "")
        if n.isdecimal() and 1 <= int(n) <= len(p._scenes(job)["scenes"]):
            runner.start(runner.regen_scene, job, int(n), form.get("prompt", "").strip() or None)
    if action == "drop":
        n = form.get("n", "")
        if n.isdecimal() and 1 <= int(n) <= len(clips.moments(job)):
            clips.toggle_drop(job, int(n))
    if action == "repick":
        clips.reset(job)
    if action in NEXT_STATUS:
        p.set_status(job, NEXT_STATUS[action])
    if action == "reject":
        runner.note(job, "")  # an old "press Retry" note would outlive the job
        runner.cancel(job)  # a running step stops at its next safe point
    if action in ("approve_script", "approve_images", "repick"):
        runner.start(runner.advance, job)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:  # page refreshes would flood the console
        pass

    def do_GET(self) -> None:
        self.dispatch(self.get)

    def do_POST(self) -> None:
        self.dispatch(self.post)

    def dispatch(self, method) -> None:
        """Host check blocks DNS rebinding; Origin check blocks other sites posting forms (CSRF)."""
        # Read the body before any reply: closing with unread data makes Windows reset the connection.
        length = self.headers.get("Content-Length", "0")
        body = self.rfile.read(min(int(length), MAX_BODY)) if length.isdecimal() else b""
        self.form = {k: v.replace("\r\n", "\n")  # textareas post CRLF; write_text would make it \r\r\n
                     for k, v in urllib.parse.parse_qsl(body.decode("utf-8", "replace"))}
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        if self.headers.get("Host") not in hosts or (
                self.command == "POST" and origin is not None and origin not in {f"http://{h}" for h in hosts}):
            return self.send_error(403)
        try:
            method(urllib.parse.urlsplit(self.path).path.split("/")[1:])
        except Exception as e:
            self.send_error(500, explain=str(e))
            raise  # the console gets the traceback

    def get(self, parts: list[str]) -> None:
        job = find_job(parts[1]) if len(parts) > 1 else None
        if parts == [""]:
            self.send_html(home())
        elif job and parts[0] == "job" and len(parts) == 2:
            self.send_html(job_page(job))
        elif job and parts[0] == "files" and len(parts) > 2:
            self.send_file(job, urllib.parse.unquote("/".join(parts[2:])))
        elif parts[0] == "static" and len(parts) == 2:
            self.send_file(STATIC, parts[1])
        else:
            self.send_error(404)

    def post(self, parts: list[str]) -> None:
        job = find_job(parts[1]) if len(parts) == 3 and parts[0] == "job" else None
        if parts == ["new"]:
            topic = self.form.get("topic", "").strip()
            if not topic:
                return self.redirect("/")
            job = p.new_job(topic)
            runner.start(runner.advance, job)
            self.redirect(f"/job/{job.name}")
        elif parts in (["topics"], ["topics", "suggest"]):
            topics = self.form.get("topics", "")
            if self.form.get("version") != fingerprint(read(runner.TOPICS)):  # don't re-queue a popped topic
                return self.send_html(home(topics), 409)
            runner.TOPICS.write_text(topics, encoding="utf-8")
            if parts[-1] == "suggest":
                lines = [l.strip() for l in topics.splitlines() if l.strip()]
                try:
                    new = p.suggest_topics(lines + [t for j in runner.jobs() if (t := read(j / "topic.txt"))])
                except Exception as e:  # quota, network or a bad reply; the typed list is already saved
                    return self.send_html(home(topics_error=f"Couldn't get suggestions: {e}"), 503)
                # appended to the file as it is now: the daily run may have taken a topic while Gemini worked
                current = [l.strip() for l in read(runner.TOPICS).splitlines() if l.strip()]
                runner.TOPICS.write_text("".join(l + "\n" for l in current + new), encoding="utf-8")
            self.redirect("/")
        elif parts == ["clips"]:
            try:
                job = clips.new_clip_job(*(self.form.get(k, "") for k in ("source", "layout", "rules", "extra")))
            except ValueError:  # stale form: the file already left the inbox
                return self.redirect("/")
            except OSError as e:  # still downloading or open in a player: Windows locks it
                return self.send_html(home(clip_error=f"Couldn't take that video ({e}). If it is still downloading "
                                                      "or open in a player, wait or close it, then try again."), 409)
            runner.start(runner.advance, job)
            self.redirect(f"/job/{job.name}")
        elif job and parts[2] == "delete":
            runner.delete(job)
            self.redirect("/")
        elif job:
            act(job, parts[2], self.form)
            self.redirect(f"/job/{job.name}")
        else:
            self.send_error(404)

    def send_html(self, body: str, status: int = 200) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, location: str) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def send_file(self, base: Path, rel: str) -> None:
        """Serve a file from inside base (a job folder or static/) only, honouring one byte range for video."""
        if not FILE_PATH.fullmatch(rel):
            return self.send_error(404)
        path = (base / rel).resolve()
        if not path.is_relative_to(base.resolve()) or not path.is_file():
            return self.send_error(404)
        size = path.stat().st_size
        start, end = 0, size - 1
        m = RANGE.fullmatch(self.headers.get("Range", ""))
        if m:
            start, end = int(m[1]), min(int(m[2] or end), end)
            if start > end:
                return self.send_error(416)
        self.send_response(206 if m else 200)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if m:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with path.open("rb") as f:
            f.seek(start)
            left = end - start + 1
            try:
                while left > 0 and (chunk := f.read(min(CHUNK, left))):
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except ConnectionError:  # browsers drop the connection when the user seeks
                pass


class Server(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"  # on Windows it lets a second dashboard bind the same port


def make_server(port: int = 0) -> ThreadingHTTPServer:
    """Bound to 127.0.0.1 only; port 0 picks a free one."""
    return Server(("127.0.0.1", port), Handler)


def main(browser=webbrowser.open) -> None:
    p.load_env()
    try:
        runner.parse_daily_time(os.environ.get("DAILY_TIME"))
    except ValueError as e:
        raise SystemExit(e)  # prints the message, exits 1; run_web.bat pauses so it stays readable
    port = int(os.environ.get("DASHBOARD_PORT") or 8765)
    try:
        server = make_server(port)
    except OSError as e:  # autostart already runs it, and the README says to run run_web.bat to open it
        if e.errno != errno.EADDRINUSE:
            raise
        url = f"http://127.0.0.1:{port}/"
        print(f"Dashboard already running at {url}")
        browser(url)
        return
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    threading.Thread(target=runner.scheduler, args=(threading.Event(),), daemon=True).start()
    runner.start(runner.resume_all)
    print(f"Shorts Dashboard: {url}  (stop: Ctrl+C or stop_web.bat)")
    browser(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
