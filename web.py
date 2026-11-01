"""Local review dashboard for the Shorts pipeline at http://127.0.0.1:<DASHBOARD_PORT>/.

Server-rendered HTML forms that POST and then redirect; no JavaScript. Every action goes through runner,
and slow steps run in background threads.
"""
import base64
import errno
import hashlib
import hmac
import html
import io
import json
import math
import mimetypes
import os
import re
import secrets
import statistics
import sys
import threading
import time
import urllib.parse
import webbrowser
import zipfile
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import analytics
import channels
import clips
import episode
import episode_video
import pipeline as p
import runner
import series
import skit

JOB_NAME = re.compile(r"[0-9a-z-]+")
# Checked before any filesystem call: no "..", "\", ":" or leading "/", so never a UNC path that leaks the NTLM hash.
FILE_PATH = re.compile(r"[\w-]+(/[\w-]+)*\.\w+", re.ASCII)
FONTS = Path(__file__).resolve().parent / "static" / "fonts"  # Fira Sans and Fira Code (OFL), self-hosted for the CSP
mimetypes.add_type("font/woff2", ".woff2")
RANGE = re.compile(r"bytes=(\d+)-(\d*)")
CHUNK = 256 * 1024
MAX_BODY = 1_000_000  # forms are a script or a topic list, a few KB
REMINDER = ("Before posting: YouTube → Altered content = Yes, Made for kids = No. Instagram/Facebook → AI info on. "
            "Keep the voice credit line.")
CLIP_REMINDER = ("Before posting: turn on Paid promotion (YouTube) or Branded content / #ad (Instagram, TikTok), "
                 "follow the campaign's rules, then submit each post link to the campaign. Post them from a separate "
                 "account, never your story channel: clips of someone else's video count as reused content, which "
                 "can cost a channel its monetization.")
NEXT_STATUS = {"approve_script": "script_ok", "approve_images": "images_ok", "repick": "clipping",
               "posted": "done", "reject": "rejected", "rerender": "images_ok", "revise_script": "script_ok"}
STALE = runner.STALE
# No scripts at all, and no framing, so another site can't overlay the buttons (clickjacking).
# The one script a page may run: the Copy buttons. The CSP pins it by hash, so nothing else, injected or not, runs.
COPY_JS = ('document.addEventListener("click",function(e){var b=e.target.closest("[data-copy]");if(!b)return;'
           'var t=document.getElementById(b.dataset.copy),v=t.value!==undefined?t.value:t.textContent;'
           'function show(s){b.textContent=s;setTimeout(function(){b.textContent="Copy"},1500)}'
           # refused (no focus, old phone browser): select it and try the old way; if that fails too, it is selected
           'function old(){t.focus();t.select&&t.select();var ok=false;try{ok=document.execCommand("copy")}catch(x){}'
           'show(ok?"Copied":"Selected")}'
           'if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(v).then(function(){'
           'show("Copied")},old)}else{old()}});')
CSP = ("default-src 'self'; style-src 'unsafe-inline'; "
       f"script-src 'sha256-{base64.b64encode(hashlib.sha256(COPY_JS.encode()).digest()).decode()}'; "
       "frame-ancestors 'none'")
SESSION_SECONDS = 30 * 24 * 3600
LOGIN_DELAY = 1.0  # seconds each wrong password costs, one guess at a time per visitor
_KEY = secrets.token_bytes(32)  # signs session cookies; a restart or a new password signs every device out
_login_locks: dict[str, threading.Lock] = {}  # one per visitor address, so a flood from one can't queue the others
ENV_FILE = p.ROOT / ".env"
_request = threading.local()  # the request's channel; ThreadingHTTPServer runs each request in its own thread
YEAR = 365 * 24 * 3600


def selected() -> channels.Channel:
    """The channel this device picked in the header (its channel cookie); Lantern Tales until it picks one."""
    return getattr(_request, "channel", None) or channels.get(None)


def channel_field() -> str:
    """Every channel-bound form names the channel it was shown in, so a tab left on Lantern still acts on Lantern
    after another tab switched this device's cookie to Roommate Wars."""
    return f'<input type="hidden" name="channel" value="{selected().key}">'


def token_path(ch: channels.Channel) -> Path:
    """The channel's YouTube sign-in; Lantern's is pipeline's YOUTUBE_TOKEN, so tests can point it elsewhere."""
    return p.YOUTUBE_TOKEN if ch.key == channels.DEFAULT else channels.token_file(ch)


def set_env(name: str, value: str) -> None:
    """Save name=value in .env for the next start, and use it now."""
    text = ENV_FILE.read_text(encoding="utf-8") if ENV_FILE.exists() else ""
    line = f"{name}={value}"
    text, found = re.subn(rf"(?m)^{name}=.*$", lambda m: line, text)
    if not found:
        text += ("\n" if text and not text.endswith("\n") else "") + line + "\n"
    ENV_FILE.write_text(text, encoding="utf-8")
    os.environ[name] = value


def set_password(new: str) -> None:
    """Save the new password in .env for the next start, use it now, and sign every other device out."""
    global _KEY
    set_env("DASHBOARD_PASSWORD", new)
    _KEY = secrets.token_bytes(32)


def public_host() -> str:
    """The Tailscale Funnel name the dashboard answers to besides this PC, e.g. my-pc.tail1234.ts.net."""
    return re.sub(r"^https?://", "", os.environ.get("PUBLIC_HOST", "").strip()).strip("/").lower()


def check_access() -> None:
    """Refuse to start with a public link and no real password: the dashboard deletes jobs and spends quotas."""
    password = os.environ.get("DASHBOARD_PASSWORD", "")
    if public_host() and not password:
        raise SystemExit("PUBLIC_HOST is set but DASHBOARD_PASSWORD is empty: anyone with the link could use it.")
    if password and len(password) < 12:
        raise SystemExit("DASHBOARD_PASSWORD must be at least 12 characters.")


def session(expiry: int) -> str:
    """A session cookie value: when it ends, signed with this run's key."""
    return f"{expiry}.{hmac.new(_KEY, str(expiry).encode(), 'sha256').hexdigest()}"


def signed_in(cookies: str) -> bool:
    try:
        value = SimpleCookie(cookies)["sid"].value
        expiry = int(value.split(".", 1)[0])
    except (CookieError, KeyError, ValueError):
        return False
    return expiry > time.time() and hmac.compare_digest(value, session(expiry))


def password_ok(given: str, client: str = "") -> bool:
    # ponytail: one guess a second per address and the map never shrinks; many addresses guess faster, but a 12+
    # character password still outlasts that for good. A global cap would let one flood lock the owner out again.
    with _login_locks.setdefault(client, threading.Lock()):
        ok = hmac.compare_digest(given.encode(), os.environ.get("DASHBOARD_PASSWORD", "").encode())
        if not ok:
            time.sleep(LOGIN_DELAY)
        return ok
CSS = """
/* Swiss-minimal dark studio (ui-ux-pro-max: Minimalism & Swiss Style, productivity palette): neutral slate ground,
   one amber action color, teal for running work, Fira Sans for words and Fira Code only for numbers and logs. */
@font-face { font-family: "Fira Sans"; font-weight: 400; font-display: swap; src: url(/fonts/fira-sans-400.woff2) format("woff2"); }
@font-face { font-family: "Fira Sans"; font-weight: 500; font-display: swap; src: url(/fonts/fira-sans-500.woff2) format("woff2"); }
@font-face { font-family: "Fira Sans"; font-weight: 600; font-display: swap; src: url(/fonts/fira-sans-600.woff2) format("woff2"); }
@font-face { font-family: "Fira Sans"; font-weight: 700; font-display: swap; src: url(/fonts/fira-sans-700.woff2) format("woff2"); }
@font-face { font-family: "Fira Code"; font-weight: 500; font-display: swap; src: url(/fonts/fira-code-500.woff2) format("woff2"); }
:root {
  color-scheme: dark;
  --bg: #0b1120; --rail: #080d19; --surface: #111a2e; --raised: #17223a; --hover: #1e2b47;
  --line: #24314d; --line-strong: #3a4a68; --done: #5b6f8f;
  --text: #f1f5f9; --muted: #a3b1c6; --faint: #8693a8;
  --amber: #f5a524; --amber-hi: #ffbb45; --amber-ink: #1c1203; --amber-soft: rgba(245, 165, 36, 0.12);
  --cyan: #2dd4bf; --cyan-dim: #145e57; --green: #4ade80; --red: #f87171; --red-soft: rgba(248, 113, 113, 0.12);
  --sans: "Fira Sans", "Segoe UI", system-ui, sans-serif; --mono: "Fira Code", "Cascadia Mono", Consolas, monospace;
}
* { box-sizing: border-box; scrollbar-color: var(--line-strong) transparent; }
html { background: var(--bg); -webkit-text-size-adjust: 100%; }
body { margin: 0; color: var(--text); font: 400 16px/1.5 var(--sans); font-feature-settings: "kern", "liga"; }
::selection { background: var(--amber); color: var(--amber-ink); }
:focus-visible { outline: 2px solid var(--amber); outline-offset: 2px; }
a { color: inherit; text-underline-offset: 3px; }
a:hover { color: var(--amber-hi); }
h1, h2, h3 { margin: 0; font-weight: 600; line-height: 1.2; text-wrap: balance; }
h1 { font-size: 30px; letter-spacing: -0.02em; } h2 { font-size: 18px; letter-spacing: -0.005em; } h3 { font-size: 15px; }
.count, .score, .words, .queue li::before, .job-head .meta { font-family: var(--mono); font-weight: 500; }
p { margin: 0; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.sprite { position: absolute; width: 0; height: 0; }
.ico { width: 20px; height: 20px; flex: none; fill: none; stroke: currentColor; stroke-width: 1.75;
       stroke-linecap: round; stroke-linejoin: round; }
.top { background: var(--rail); border-bottom: 1px solid var(--line); }
.top-in { max-width: 1440px; margin: 0 auto; padding: 14px 24px; display: flex; align-items: center; gap: 16px; }
.brand { display: inline-flex; align-items: center; gap: 10px; color: #f4e6c8; text-decoration: none;
         font: 700 15px/1 Georgia, "Times New Roman", serif; letter-spacing: 0.16em; text-transform: uppercase; }
.brand:hover { color: #fff3da; }
.lamp { width: 24px; height: 24px; }
.local { margin-left: auto; font-size: 13px; color: var(--faint); }
/* The channel switch: the picked channel raised, the other one quiet, like a two-way toggle. */
.chan { display: flex; gap: 2px; padding: 2px; background: var(--surface); border: 1px solid var(--line);
        border-radius: 8px; }
.chan button { min-height: 32px; padding: 0 12px; font-size: 13px; color: var(--muted); background: transparent;
               border-color: transparent; }
.chan button:hover { color: var(--text); background: var(--hover); border-color: transparent; }
.chan button[aria-current] { color: var(--text); background: var(--raised); border-color: var(--line-strong); }
.lines { margin: 12px 0 0; padding-left: 2em; display: grid; gap: 6px; }
.lines li::marker { font: 500 13px var(--mono); color: var(--faint); }
.lines .meta { margin-left: 8px; }
.wrap { max-width: 1440px; margin: 0 auto; padding: 24px 24px 64px; }
label { display: block; margin: 0 0 6px; font-size: 14px; font-weight: 600; color: var(--muted); }
:is(input, textarea, select, .checks, .actions) + label { margin-top: 14px; }
input:is([type=text], [type=password]), textarea, select { width: 100%; font: inherit; color: var(--text); background: var(--rail);
  border: 1px solid var(--line-strong); border-radius: 6px; padding: 10px 12px; caret-color: var(--amber); }
textarea { resize: vertical; line-height: 1.55; }
:is(input, textarea, select):hover { border-color: var(--line-strong); }
:is(input, textarea, select):focus { outline: none; border-color: var(--amber); box-shadow: 0 0 0 3px var(--amber-soft); }
:is(input, textarea)[readonly] { background: var(--surface); }
::placeholder { color: var(--faint); opacity: 1; }
.actions { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-top: 14px; }
form.inline { display: inline; }
button, a.btn { display: inline-flex; align-items: center; justify-content: center; gap: 8px; min-height: 40px;
  padding: 0 16px; font: inherit; font-size: 15px; font-weight: 600; line-height: 1; color: var(--text);
  background: var(--raised); border: 1px solid var(--line-strong); border-radius: 6px; cursor: pointer;
  text-decoration: none; transition: background-color 0.15s, border-color 0.15s, color 0.15s; }
:is(button, a.btn):hover { background: var(--hover); border-color: var(--line-strong); }
:is(button, a.btn):active { transform: translateY(1px); }
.top-in .nav { font-size: 14px; font-weight: 600; color: var(--muted); text-decoration: none; }
.top-in .nav:hover { color: var(--text); }
.downloads { margin-top: 12px; }
.viral h2 .score { margin-left: 6px; font-size: 16px; color: var(--text); }
.cover { display: grid; grid-template-columns: 180px minmax(0, 1fr); gap: 24px; align-items: start; }
.cover img { display: block; width: 180px; height: 320px; object-fit: cover; border-radius: 8px; background: var(--rail); }
.cover h2 { margin-bottom: 14px; }
@media (max-width: 560px) { .cover { grid-template-columns: minmax(0, 1fr); } }
.copy-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin: 14px 0 6px; }
.copy-row:first-child { margin-top: 0; }
.copy-row label { margin: 0; }
button.copy { min-height: 30px; padding: 0 12px; font-size: 13px; }
button:disabled, button:disabled:hover { cursor: progress; opacity: 0.6; transform: none; background: var(--raised);
                                         border-color: var(--line-strong); }
button.primary, button.go { color: var(--amber-ink); background: var(--amber); border-color: var(--amber); }
button.primary:hover, button.go:hover { background: var(--amber-hi); border-color: var(--amber-hi); }
button.quiet { color: var(--red); background: transparent; border-color: rgba(248, 113, 113, 0.45); }
button.quiet:hover { color: #ffb3a6; background: var(--red-soft); border-color: var(--red); }
.del summary { display: inline-flex; align-items: center; min-height: 40px; padding: 0 6px; list-style: none;
  cursor: pointer; color: var(--red); font-size: 14px; font-weight: 600; }
.del summary::-webkit-details-marker { display: none; }
.del summary:hover { color: #ffb3a6; text-decoration: underline; }
.del form { display: grid; gap: 10px; justify-items: start; margin: 2px 0 6px; }
.del p { font-size: 13px; color: var(--muted); max-width: 36ch; }
.panel { background: var(--surface); border: 1px solid var(--line); border-radius: 8px; padding: 18px; min-width: 0; }
.hint { color: var(--muted); font-size: 14px; }
h2 + .hint { margin-top: 4px; }
.empty { color: var(--faint); font-size: 14px; padding: 10px 4px 6px; }
.alert { padding: 12px 14px; border-radius: 6px; background: var(--red-soft); border: 1px solid rgba(248, 113, 113, 0.4);
         color: #ffd6cf; overflow-wrap: anywhere; }
.notice { padding: 12px 14px; border-radius: 6px; background: var(--amber-soft); border: 1px solid rgba(245, 165, 36, 0.35);
          color: #f8dcb0; font-size: 14px; }
.path { color: var(--text); overflow-wrap: anywhere; }
.after { margin-top: 12px; }
.you { color: var(--amber); } .work { color: var(--cyan); } .bad { color: var(--red); } .ok { color: var(--green); }
.off { color: var(--faint); }
/* Home: a review board (Your turn, Working, Done) and a rail for planning. */
.studio { display: grid; grid-template-columns: minmax(0, 1fr) 340px; gap: 24px; align-items: start; }
.start { display: flex; align-items: center; gap: 10px; margin: 0 0 20px; padding: 12px 12px 12px 18px;
         background: var(--surface); border: 1px solid var(--line); border-radius: 8px; }
.start label { margin: 0; font-size: 16px; color: var(--text); white-space: nowrap; }
.start input { flex: 1; min-width: 0; }
.start-note { margin: -8px 0 20px; }
.login { max-width: 400px; margin: 10vh auto 0; }
.login h1 { font-size: 22px; }
.login label { margin-top: 18px; }
.login + .login { margin-top: 16px; }
.choices { border: 0; padding: 0; margin: 14px 0 0; min-width: 0; }
.choices legend { padding: 0; font-size: 14px; font-weight: 600; color: var(--muted); }
.login .choice { display: flex; gap: 10px; align-items: baseline; margin: 12px 0 0; font-size: 15px; font-weight: 400;
  color: var(--text); cursor: pointer; }
.choice input { accent-color: var(--amber); }
.choice:has(input:disabled) { color: var(--muted); cursor: default; }
.board { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; align-items: start; }
.col { min-width: 0; }  /* a lane is a heading over its cards, not a box around them */
.col-head { display: flex; align-items: center; gap: 8px; padding: 2px 2px 12px; border-bottom: 1px solid var(--line);
            margin-bottom: 12px; }
.col-head h2 { font-size: 13px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; }
.count { min-width: 26px; padding: 2px 8px; border-radius: 99px; background: var(--raised); color: var(--muted);
         font-size: 13px; font-weight: 600; text-align: center; font-variant-numeric: tabular-nums; }
.count.on { background: var(--amber); color: var(--amber-ink); }
.cards { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
.card { background: var(--raised); border: 1px solid var(--line); border-radius: 6px;
        transition: background-color 0.15s, border-color 0.15s; }
.card:hover { background: var(--hover); border-color: var(--line-strong); }
.card > a { display: grid; grid-template-columns: 54px minmax(0, 1fr); gap: 12px; padding: 10px; border-radius: 6px;
            color: inherit; text-decoration: none; }
.thumb { display: grid; place-items: center; width: 54px; height: 96px; border-radius: 6px; object-fit: cover;
         background: var(--rail); color: var(--faint); }
.card-body { display: grid; align-content: start; gap: 5px; min-width: 0; }
.card h3 { overflow-wrap: anywhere; }
.card .state { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; overflow: hidden;
               font-size: 14px; line-height: 1.4; overflow-wrap: anywhere; }
.meta { font-size: 13px; color: var(--faint); }
.card-foot { display: flex; flex-wrap: wrap; align-items: center; gap: 0 18px; padding: 0 10px 4px 76px; }
.pick { display: inline-flex; align-items: center; gap: 7px; min-height: 30px; margin: 0; font-size: 13px;
        font-weight: 600; color: var(--faint); cursor: pointer; }
.pick:hover, .pick:has(:checked) { color: var(--text); }
.pick input { width: 16px; height: 16px; margin: 0; accent-color: var(--amber); }
.bulk { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px; margin: 0 0 12px; font-size: 14px; }
.bulk a { color: var(--text); font-weight: 600; text-decoration-color: var(--line-strong); text-underline-offset: 4px; }
.bulk a:hover { color: var(--amber-hi); text-decoration-color: currentColor; }
.bulk .hint { font-size: 13px; }
.bulk .del summary { min-height: 30px; padding: 0; font-size: 13px; }
.bulk .del[open] { flex-basis: 100%; }
.bulk .del > div { display: grid; gap: 10px; justify-items: start; margin-top: 4px; }
.card .del summary { min-height: 30px; padding: 0; color: var(--faint); font-size: 13px; }
.card .del summary:hover, .card .del[open] summary { color: var(--red); }
.card.off .thumb { opacity: 0.55; filter: grayscale(1); }
.thumb.wide { width: 96px; height: 54px; }  /* an episode's 16:9 thumbnail */
.card > a:has(.wide) { grid-template-columns: 96px minmax(0, 1fr); }
.card:has(.wide) .card-foot { padding-left: 118px; }
.folded { margin-top: 10px; }
.folded > summary { display: flex; align-items: center; gap: 8px; min-height: 40px; padding: 0 4px; cursor: pointer;
                    list-style: none; color: var(--muted); font-size: 14px; font-weight: 600; }
.folded > summary::-webkit-details-marker { display: none; }
.folded > summary::before { content: ""; width: 7px; height: 7px; margin: 0 3px; border: solid currentColor;
                            border-width: 0 2px 2px 0; transform: rotate(-45deg); transition: transform 0.15s; }
.folded[open] > summary::before { transform: rotate(45deg); }
.folded > summary:hover { color: var(--text); }
/* The pipeline's six steps: amber where you act, a cyan sweep while a step runs, coral when stopped. */
.track { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 3px; margin: 3px 0 1px; }
.track i { height: 4px; border-radius: 2px; background: var(--line-strong); }
.track i.done, .steps .done::before { background: var(--done); }
.track.you i.now, .steps.you .now::before { background: var(--amber); }
.track.bad i.now, .steps.bad .now::before { background: var(--red); }
.track.work i.now, .steps.work .now::before {
  background: linear-gradient(90deg, var(--cyan-dim) 0 25%, var(--cyan) 50%, var(--cyan-dim) 75% 100%) 0 0 / 300% 100%;
  animation: sweep 1.6s linear infinite; }
.track.ok i, .steps.ok li::before { background: var(--green); }
.track.off i, .steps.off li::before { background: var(--line); }
@keyframes sweep { from { background-position: 100% 0; } to { background-position: 0 0; } }
.spin { display: inline-block; width: 0.85em; height: 0.85em; margin-right: 7px; vertical-align: -0.08em;
        border: 2px solid var(--cyan); border-right-color: transparent; border-radius: 50%; animation: spin 0.8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.lead { max-width: 62ch; margin: 10px 0 20px; font-size: 20px; line-height: 1.45; color: var(--muted); text-wrap: pretty; }
.lead b { font: 500 21px var(--mono); color: var(--text); }
.lead a { color: var(--text); font-weight: 600; text-decoration-color: var(--line-strong); }
.road-track { position: relative; height: 8px; margin: 26px 8px 38px; border-radius: 4px; background: var(--line); }
.road-track > i { position: absolute; inset: 0 auto 0 0; border-radius: 4px; background: var(--green);
                  transform-origin: left; animation: grow 0.5s cubic-bezier(0.16, 1, 0.3, 1) both; }
.road-lamp { position: absolute; top: 50%; width: 18px; height: 18px; margin: -9px 0 0 -9px; border-radius: 50%;
        background: #f4e6c8; border: 4px solid var(--surface); box-shadow: 0 2px 6px rgba(0, 0, 0, 0.45);
        animation: walk 0.5s cubic-bezier(0.16, 1, 0.3, 1) both; }
.road-track ol { list-style: none; margin: 0; padding: 0; }
.road-track li { position: absolute; top: 18px; transform: translateX(-50%); font: 500 12px var(--mono);
                 color: var(--faint); }
.road-track li:last-child { transform: translateX(-100%); }
.road-track li::before { content: ""; position: absolute; top: -14px; left: 50%; width: 1px; height: 6px;
                         background: var(--line-strong); }
.road-track li:last-child::before { left: 100%; }
.bars { list-style: none; margin: 14px 0 0; padding: 0; display: grid; gap: 16px; }
.bars li { display: grid; gap: 7px; }
.bars a { font-weight: 600; text-decoration-color: var(--line-strong); overflow-wrap: anywhere; }
.bar { display: block; height: 10px; border-radius: 5px; background: var(--line); overflow: hidden; }
.bar i { display: block; height: 100%; border-radius: 5px; background: var(--green); transform-origin: left;
         animation: grow 0.45s cubic-bezier(0.16, 1, 0.3, 1) both; animation-delay: calc(var(--n, 0) * 30ms); }
.nums { font-size: 13px; color: var(--muted); }
.title-row { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; }
.x { padding: 1px 8px; border-radius: 99px; border: 1px solid var(--line-strong); font: 500 12px var(--mono); color: var(--muted); white-space: nowrap; }
.x.hot { border-color: var(--green); color: var(--green); }
.fmt { justify-self: start; padding: 1px 8px; border-radius: 99px; background: var(--raised); font-size: 12px;
       font-weight: 600; color: var(--muted); white-space: nowrap; }
/* Story formats: one row each, the bar its median views a day against the best median, then testing or best. */
.formats { list-style: none; margin: 14px 0 0; padding: 0; display: grid; gap: 10px; }
.formats li { display: grid; grid-template-columns: 6.5em minmax(48px, 1fr) 12.5em 4em; align-items: center; gap: 12px;
              font-size: 14px; }
.formats .bar { height: 6px; }
.formats .nums { text-align: right; white-space: nowrap; }
.formats li > :last-child { font-size: 13px; font-weight: 600; }
.nums b { font: 500 14px var(--mono); color: var(--text); }
.sc summary { width: fit-content; min-height: 32px; display: flex; align-items: center; font-size: 13px;
              font-weight: 600; color: var(--muted); cursor: pointer; }
.sc summary:hover { color: var(--amber-hi); }
.sc[open] { padding: 4px 14px 14px; border: 1px solid var(--line); border-radius: 8px; background: var(--raised); }
.sc .key { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; margin: 6px 0 10px; font-size: 13px;
           color: var(--muted); }
.sc .key span { width: 16px; height: 2px; background: var(--green); }
.sc .key span.typ { margin-left: 10px; background: repeating-linear-gradient(90deg, var(--faint) 0 4px, transparent 4px 7px); }
.sc .key em { margin-left: auto; font: 500 12px var(--mono); font-style: normal; color: var(--faint); }
.spark { display: block; width: 100%; height: 120px; overflow: visible; }
.spark polyline { fill: none; stroke-width: 2; stroke-linejoin: round; stroke-linecap: round;
                  vector-effect: non-scaling-stroke; }
.spark .me { stroke: var(--green); }
.spark .typ { stroke: var(--faint); stroke-dasharray: 4 3; }
.spark line { stroke: var(--line-strong); stroke-width: 1; vector-effect: non-scaling-stroke; }
.spark-axis { display: flex; justify-content: space-between; gap: 8px; margin-top: 4px; font: 500 12px var(--mono);
              color: var(--faint); }
.sc-table { width: 100%; margin: 12px 0 8px; border-collapse: collapse; font-size: 13px; }
.sc-table th { text-align: left; font-weight: 600; color: var(--muted); }
.sc-table td { font: 500 13px var(--mono); text-align: right; }
.sc-table :is(th, td) { padding: 6px 0; border-top: 1px solid var(--line); }
.sc-table tr:first-child :is(th, td) { border-top: 0; text-align: right; }
@keyframes grow { from { transform: scaleX(0.02); } }
@keyframes walk { from { left: 0; } }
.ideas li { margin: 6px 0; }
.report { display: grid; gap: 16px; }
.strip { display: grid; grid-template-columns: auto minmax(0, 1fr); align-items: center; gap: 10px 28px;
         margin-bottom: 16px; padding: 12px 18px; background: var(--surface); border: 1px solid var(--line);
         border-radius: 12px; }
.strip h2 { font-size: 13px; font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase; color: var(--muted); }
.strip-head { display: grid; gap: 3px; min-width: 160px; }
.strip-head p { margin: 0; font-size: 14px; color: var(--muted); }
.strip-head b { font: 500 16px var(--mono); color: var(--text); }
.mini-road { position: relative; height: 5px; margin: 6px 6px 0 0; border-radius: 3px; background: var(--line); }
.mini-road > i { position: absolute; inset: 0 auto 0 0; border-radius: 3px; background: var(--green); }
.mini-road .road-lamp { width: 12px; height: 12px; margin: -6px 0 0 -6px; border-width: 3px; box-shadow: none;
                        animation: none; }
.strip-shorts { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; min-width: 0; }
.strip-shorts li { display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(60px, 160px) 72px;
                   align-items: center; gap: 12px; font-size: 14px; }
.strip-shorts a { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-weight: 600;
                  text-decoration: none; }
.strip-shorts a:hover { text-decoration: underline; }
.strip-shorts .bar { height: 6px; }
.strip-shorts .nums { text-align: right; white-space: nowrap; }
.strip h2 a { color: inherit; text-decoration: none; }
.strip h2 a:hover { color: var(--amber-hi); }
@media (max-width: 900px) {
  .strip { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 640px) {
  .strip-shorts li { grid-template-columns: minmax(0, 1fr) auto 64px; }
  .strip-shorts .bar { display: none; }
  .formats li { grid-template-columns: minmax(0, 1fr) auto 4em; gap: 6px 12px; }
  .formats .bar { grid-column: 1 / -1; grid-row: 2; }  /* the bar drops under its row on a phone */
}
.report .lead { margin-bottom: 4px; }
.bars + .hint { margin-top: 16px; }
.pct { font-family: var(--mono); font-weight: 500; margin-right: 6px; }
progress.bar { display: block; width: 100%; height: 6px; margin: 2px 0 4px; border: 0; border-radius: 3px;
               background: var(--line); accent-color: var(--cyan); }
progress.bar::-webkit-progress-bar { background: var(--line); border-radius: 3px; }
progress.bar::-webkit-progress-value { background: var(--cyan); border-radius: 3px; }
progress.bar::-moz-progress-bar { background: var(--cyan); border-radius: 3px; }
.rail { display: grid; gap: 16px; }
.queue { list-style: none; margin: 14px 0 0; padding: 0; display: grid; gap: 2px; counter-reset: q; }
.queue .end { display: flex; align-items: center; gap: 2px; }
/* Rows 2+ have the first row's Start now under their hook. With a mouse a row looks like the rest until hovered (or
   reached by keyboard), then like the first: its colors and its button; still focusable while hidden. Touch screens
   have no hover: there the button always shows. */
@media (hover: hover) {
  .queue li:not(:first-child):not(:hover):not(:focus-within) .go { position: absolute; width: 1px; height: 1px;
    overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
  .queue li:not(:first-child):is(:hover, :focus-within) { background: var(--amber-soft); }
  .queue li:not(:first-child):is(:hover, :focus-within) .score { color: var(--amber); }
}
button.icon { min-height: 32px; width: 32px; padding: 0; justify-content: center; color: var(--faint);
              background: transparent; border-color: transparent; }
button.icon:hover { color: var(--red); background: var(--red-soft); border-color: transparent; }
.queue li { display: grid; grid-template-columns: 18px minmax(0, 1fr) auto; gap: 10px; align-items: baseline;
            padding: 8px; border-radius: 8px; counter-increment: q; position: relative; }
.queue li::before { content: counter(q); color: var(--faint); font-size: 13px; text-align: right;
                    font-variant-numeric: tabular-nums; }
.queue li:first-child { background: var(--amber-soft); }
.queue b { font-weight: 600; overflow-wrap: anywhere; }
.queue .hook { display: block; font-size: 13px; color: var(--muted); }
.queue .when { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; margin-top: 8px; font-size: 12px;
               font-weight: 600; color: var(--amber); }
.rivals { list-style: none; margin: 12px 0 0; padding: 0; display: grid; gap: 2px; }
.rivals li { padding: 8px 0; border-top: 1px solid var(--line); }
.rivals li:first-child { border-top: 0; }
.rivals a { font-weight: 600; overflow-wrap: anywhere; }
.rivals .meta { display: block; font-size: 13px; color: var(--muted); }
button.small { min-height: 30px; padding: 0 12px; font-size: 13px; }
.score { font-size: 13px; font-weight: 600; color: var(--muted); font-variant-numeric: tabular-nums; }
.queue li:first-child .score { color: var(--amber); }  /* amber only where the next thing happens */
.checks { list-style: none; margin: 8px 0 0; padding: 0; display: grid; gap: 3px; font-size: 13px; color: var(--muted); }
.checks li { display: flex; align-items: baseline; gap: 8px; }
.checks li::before { content: ""; flex: none; width: 7px; height: 7px; border-radius: 50%; background: var(--green);
                     transform: translateY(-1px); }
.checks li.fix { color: #f8dcb0; } .checks li.fix::before { background: var(--amber); }
.checks li form { margin-left: auto; flex: none; }
.queue + .hint { padding: 6px 8px 0; }
.fold > summary::-webkit-details-marker { display: none; }
.niche textarea { margin-top: 10px; resize: vertical; font-size: 15px; }
.niche .actions { margin-top: 10px; }
.niche .hint { margin-top: 10px; font-size: 13px; }
.series .season { display: grid; gap: 4px; margin-top: 10px; }
.series .rivals form { margin-top: 8px; }
.first-run { display: grid; gap: 14px; justify-items: start; padding: 28px; }
.first-run h2 { font-size: 22px; }
.first-run p { max-width: 62ch; color: var(--muted); }
.first-run .hint { font-size: 14px; }
.fold > summary { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; column-gap: 12px;
                  cursor: pointer; list-style: none; }
.fold > summary .hint { grid-column: 1; }
.fold > summary::after { content: ""; grid-column: 2; grid-row: 1 / span 2; width: 8px; height: 8px; margin-right: 4px;
                         border: solid var(--muted); border-width: 0 2px 2px 0; transform: rotate(45deg);
                         transition: transform 0.15s; }
.fold[open] > summary { margin-bottom: 14px; }
.fold[open] > summary::after { transform: rotate(-135deg); }
.fold > summary:hover h2 { color: var(--amber-hi); }
/* Job page: title, one progress card holding the next action, then the work and the activity log. */
.job { max-width: 1180px; margin: 0 auto; display: grid; gap: 18px; }
.back { display: inline-flex; align-items: center; gap: 4px; justify-self: start; min-height: 32px; color: var(--muted);
        font-size: 14px; font-weight: 600; text-decoration: none; }
.back .ico { width: 18px; height: 18px; }
.job-head .meta { margin-top: 6px; }
.status-card { display: grid; gap: 14px; }
.steps { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 6px; }
.steps li { display: grid; gap: 8px; min-width: 0; font-size: 13px; color: var(--faint); }
.steps li::before { content: ""; height: 6px; border-radius: 3px; background: var(--line-strong); }
.steps li span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.steps .done { color: var(--muted); }
.steps .now { color: var(--text); font-weight: 600; }
.status { font-size: 18px; font-weight: 600; overflow-wrap: anywhere; }
.status-card .actions { margin-top: 0; }
.status-card .actions > form:has(> button.quiet) { margin-left: auto; }
.section-head { display: grid; gap: 4px; }
.log { margin: 12px 0 0; color: var(--muted); font: 500 13px/1.7 var(--mono);
       white-space: pre-wrap; overflow-wrap: anywhere; }
.log .last { color: var(--text); font-weight: 600; }
.script { display: grid; grid-template-columns: minmax(0, 72ch) minmax(0, 1fr); gap: 12px 32px; align-items: start; }
.script-head, .script textarea { grid-column: 1; }
.script textarea { field-sizing: content; min-height: 16em; font-size: 17px; line-height: 1.65; }
.script .words { grid-column: 2; grid-row: 2; display: grid; gap: 10px; align-content: start; padding-top: 10px; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 16px; }
.grid.clips { align-items: start; }
.shot { display: flex; flex-direction: column; gap: 10px; padding: 12px; }
.shot img, .shot video { display: block; width: 100%; aspect-ratio: 9 / 16; object-fit: cover; border-radius: 8px;
                         background: var(--rail); }
.shot .narr { font-size: 14px; color: var(--muted); }
.shot form { margin-top: auto; }
.shot .actions { margin-top: 10px; }
.shot.dropped h3 { color: var(--faint); text-decoration: line-through; }
video { display: block; width: 100%; max-height: 78vh; border-radius: 6px; background: #000; }
.watch { display: grid; grid-template-columns: minmax(240px, 360px) minmax(0, 1fr); gap: 24px; align-items: start; }
.watch video { aspect-ratio: 9 / 16; }
.watch h2 { margin-bottom: 14px; }
.watch :is(.notice, .hint) { margin-top: 16px; }
.watch .notice + .notice { margin-top: 10px; }
.solo { max-width: 400px; }
.watch.wide { grid-template-columns: minmax(0, 3fr) minmax(0, 2fr); }
.watch.wide video { aspect-ratio: 16 / 9; }
.watch.wide img { display: block; width: min(100%, 320px); height: auto; margin-top: 12px; border-radius: 6px; }
.chapters { list-style: none; margin: 12px 0 0; padding: 0; display: grid; gap: 6px; font-size: 14px; }
.chapters li { display: grid; grid-template-columns: 3.5em minmax(0, 1fr); gap: 12px; align-items: baseline; }
.chapters .t { font: 500 13px var(--mono); color: var(--muted); }
.cards.shorts { grid-template-columns: repeat(auto-fill, minmax(min(280px, 100%), 1fr)); margin-top: 12px; }
@media (max-width: 1360px) { .studio { grid-template-columns: minmax(0, 1fr) 300px; } }
@media (max-width: 1180px) {  /* below this the board needs the rail's width; the rail moves under it */
  .studio { grid-template-columns: minmax(0, 1fr); }
  .rail { grid-template-columns: repeat(2, minmax(0, 1fr)); align-items: start; }
}
@media (max-width: 900px) {
  .board, .script { grid-template-columns: minmax(0, 1fr); }
  .script .words { grid-column: 1; grid-row: auto; padding-top: 0; }
}
@media (max-width: 720px) {
  .rail, .watch, .watch.wide { grid-template-columns: minmax(0, 1fr); }
  .watch video { max-height: 70vh; }
}
@media (max-width: 640px) {
  .top-in { padding: 12px 16px; flex-wrap: wrap; gap: 8px 14px; } .local { display: none; }
  .brand { margin-right: auto; }  /* the links wrap under the wordmark when the row is too narrow */
  .chan { order: 1; flex: 1 0 100%; } .chan form { flex: 1; } .chan button { width: 100%; }  /* its own row */
  .wrap { padding: 16px 16px 48px; }
  h1 { font-size: 24px; }
  .start { flex-wrap: wrap; padding: 14px; }
  .start label, .start input, .start button { flex: 1 0 100%; }
  .steps li { font-size: 11px; }
  .status { font-size: 17px; }
}
@media (pointer: coarse) {  /* phones: every control at least 44 px tall, so thumbs never miss */
  button, a.btn, button.small, button.copy, .del summary, .card .del summary, .bulk .del summary,
  .folded > summary, .pick, .back { min-height: 44px; }
  button.icon { width: 44px; }
  button.small, button.copy { padding: 0 14px; font-size: 14px; }
  .pick input { width: 20px; height: 20px; }
}
/* Page to page on this site cross-fades instead of flashing; Start now's topic flies from Up next into Working: the old
   page's first topic and the new page's card share the view-transition name "started" (home(started=...)). CSS only. */
@media (prefers-reduced-motion: no-preference) {
  @view-transition { navigation: auto; }
  ::view-transition-old(root) { animation: 90ms ease-out both vt-out; }  /* quick and clean: the old page clears
     first instead of both pages showing through each other */
  ::view-transition-new(root) { animation: 140ms ease-out 40ms both vt-in; }
  ::view-transition-group(started) { animation-duration: 0.32s; animation-timing-function: cubic-bezier(0.2, 0.8, 0.2, 1); }
  ::view-transition-old(started), ::view-transition-new(started) { animation-duration: 0.32s; }
  .queue li:first-child { view-transition-name: started; }
  .queue:has(.go:focus-within) li:first-child { view-transition-name: none; }  /* another row's Start now: */
  .queue li:has(.go:focus-within) { view-transition-name: started; }  /* that row flies instead */
  .rail:has(.series form:focus-within) .queue li:first-child { view-transition-name: none; }  /* Make next episode: */
  .series:has(form:focus-within) .season { view-transition-name: started; }  /* the season flies into Working */
}
@keyframes arrived { from { box-shadow: 0 0 0 2px var(--amber), 0 0 28px var(--amber-soft); } }
@keyframes vt-out { to { opacity: 0; } }
@keyframes vt-in { from { opacity: 0; } }
@media (prefers-reduced-motion: reduce) {
  .track.work i.now, .steps.work .now::before { animation: none; }
  .spin { animation: none; border-right-color: var(--cyan); opacity: 0.6; }
  .bar i, .road-track > i, .road-lamp { animation: none; }
  * { transition: none !important; }
}
"""
# Drawn icons: a page for a story, a play frame for clips, a back chevron, a trash can. Stroke styles come from .ico.
SPRITE = ('<svg class="sprite" aria-hidden="true">'
          '<symbol id="i-story" viewBox="0 0 24 24"><path d="M7 3.5h6.5L18 8v12.5H7z"/><path d="M13.5 3.5V8H18"/>'
          '<path d="M10 12.5h5M10 16h5"/></symbol>'
          '<symbol id="i-clip" viewBox="0 0 24 24"><rect x="3.5" y="5.5" width="17" height="13" rx="2.5"/>'
          '<path d="M10.5 9.5v5l4.5-2.5z"/></symbol>'
          '<symbol id="i-back" viewBox="0 0 24 24"><path d="M14.5 6l-6 6 6 6"/></symbol>'
          '<symbol id="i-trash" viewBox="0 0 24 24"><path d="M4.5 7h15M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13"/>'
          '<path d="M10.5 11v5.5M13.5 11v5.5"/></symbol></svg>')
TRASH = '<svg class="ico" aria-hidden="true"><use href="#i-trash"/></svg>'
LAMP = ('<svg class="lamp" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="#f4e6c8" stroke-width="1.5" '
        'stroke-linecap="round" stroke-linejoin="round"><path d="M12 2v2.5"/><path d="M9.5 4.5h5l1.5 3H8z"/>'
        '<rect x="7.5" y="7.5" width="9" height="10" rx="2"/>'
        '<rect x="10.25" y="10" width="3.5" height="5" rx="1.75" fill="#f2a43a" stroke="none"/>'
        '<path d="M6.5 20.5h11M9 17.5v3M15 17.5v3"/></svg>')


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


def is_episode(job: Path) -> bool:
    """A long-form episode (episode.json), on either channel: its own page, and its 16:9 thumbnail on its card."""
    return (job / "episode.json").exists()


def is_skit(job: Path) -> bool:
    """Roommate Wars' jobs but its episodes, and a Short cut from an episode on either channel: made from skit.json."""
    return not is_episode(job) and (channels.job_channel(job).kind == "skit" or (job / "from_episode.json").exists())


def from_episode(job: Path) -> dict:
    """An episode Short's from_episode.json ({"season", "n", "episode_job"}); {} when it has none or it is broken."""
    try:
        return json.loads((job / "from_episode.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def kind_label(job: Path) -> str:
    if is_episode(job):
        return "Episode"
    if (job / "from_episode.json").exists():
        return f"Short · Ep. {esc(from_episode(job).get('n', ''))}"
    return "Clips" if clips.is_clip(job) else "Skit" if is_skit(job) else "Story"


def login_page(error: str = "") -> str:
    note = f'<p class="alert after">{esc(error)}</p>' if error else ""
    return page('<form class="panel login" method="post" action="/login"><h1>Sign in</h1>'
                '<p class="hint">This dashboard is private. On a shared computer, use a private window.</p>'
                '<label for="pw">Password</label>'
                '<input id="pw" type="password" name="password" required autofocus autocomplete="current-password">'
                f'{note}<div class="actions"><button class="primary">Sign in</button></div></form>',
                title="Sign in", nav=False)


INFO = {
    "about": ("About Shorts Studio",
              "Shorts Studio is a private tool its owner runs on their own computer to make short story videos and "
              "upload them to their own YouTube channel. It is not offered to anyone else, and only its owner can sign in."),
    "privacy": ("Privacy policy",
                "Shorts Studio asks Google for one permission, youtube.upload, and uses it only to upload videos its "
                "owner made to the owner's own YouTube channel, when the owner presses Upload. The sign-in token stays "
                "on the owner's computer. Shorts Studio reads no other Google or YouTube data, and never shares, sells "
                "or sends any data to anyone else. You can revoke its access at any time at "
                "https://myaccount.google.com/permissions."),
}


def info_page(name: str) -> str:
    """The public About and Privacy pages Google's sign-in screen links to; nothing on them is private."""
    title, text = INFO[name]
    return page(f'<article class="panel login"><h1>{title}</h1><p class="after">{esc(text)}</p></article>',
                title=title, nav=False)


IMAGE_CHOICES = {"both": "Both at once, fastest: this PC and Cloudflare together, this PC alone once Cloudflare's "
                         "daily limit is used up",
                 "auto": "Auto: this PC while you're here, Cloudflare while you're away",
                 "pc": "This PC (about 90 s an image, no daily limit)",
                 "cloud": "Cloudflare (seconds an image, about 60 a day)"}


def local_images_ready() -> bool:
    return (p.LOCAL_DIR / "bin" / "sd-cli.exe").exists()


MILESTONES = (100, 1_000, 10_000, 100_000, 1_000_000, 10_000_000)  # Shorts views; 10M in 90 days opens ad money


def short_count(n: int) -> str:
    return f"{n // 1_000_000}M" if n >= 1_000_000 else f"{n // 1_000}K" if n >= 1_000 else str(n)


def outlier(x: float) -> str:
    """The outlier score: views a day against the channel's usual (median) Short. 2x and up is an outlier: the
    topic, title or hook to repeat."""
    hot = x >= 2
    return (f'<span class="x{" hot" if hot else ""}" title="{x:.1f} times your usual Short\'s views a day">'
            f'{x:.1f}x{" outlier" if hot else ""}</span>')


PERIODS = (("First 24 hours", 24), ("First 7 days", 7 * 24), ("First 28 days", 28 * 24))


def views_text(n: float | None) -> str:
    return "—" if n is None else f"{n:,.0f}"


def scorecard(v: dict, others: list[dict], log: dict) -> str:
    """One Short's scorecard, folded under its bar, like vidIQ's: its views by hours since posting against the
    typical (median) Short's at the same age, from the views log, then its first 24 hours, 7 and 28 days against
    typical, and engagement (likes per view; the feed has no comment counts)."""
    mine, theirs = analytics.curve(v, log), [analytics.curve(o, log) for o in others]
    eng = f'<p class="nums"><b>{v["likes"] / v["views"]:.1%}</b> engagement (likes per view)</p>' if v["views"] else ""
    if len(mine) < 2:
        return (f'<details class="sc"><summary>Scorecard</summary><p class="hint">Its curve starts once this dashboard '
                f'has logged its views; that happens each time Analytics or home checks YouTube.</p>{eng}</details>')
    span, typ = mine[-1][0], []
    for i in range(31):
        t = analytics.typical(theirs, span * i / 30)
        if t is not None:  # a Short dropping out of the median can't make the typical count fall: views only grow
            typ.append((span * i / 30, max(t, typ[-1][1] if typ else 0)))
    top = max([n for _, n in mine] + [t for _, t in typ]) or 1
    def line(points, cls, name):  # y runs 98 (no views) up to 6 (the most), so the line never touches the edge
        return (f'<polyline class="{cls}" points="' + " ".join(f"{h / span * 300:.1f},{98 - n / top * 92:.1f}"
                                                            for h, n in points) + f'"><title>{name}</title></polyline>')
    rows = "".join(f'<tr><th scope="row">{label}</th><td>{views_text(analytics.at(mine, h))}</td>'
                   f'<td>{views_text(analytics.typical(theirs, h))}</td></tr>' for label, h in PERIODS)
    age = f"{span / 24:.0f} days" if span >= 48 else f"{span:.0f} hours"
    return (f'<details class="sc"><summary>Scorecard</summary><p class="key"><span class="me"></span>This Short '
            f'<span class="typ"></span>Typical Short at the same age<em>{top:,.0f} views at the top</em></p>'
            f'<svg class="spark" viewBox="0 0 300 100" preserveAspectRatio="none" role="img" aria-label="Views by hours'
            f' since posting, this Short against the typical one; the table below has the numbers">'
            f'<line x1="0" y1="98" x2="300" y2="98"/>{line(typ, "typ", "Typical") if len(typ) > 1 else ""}'
            f'{line(mine, "me", "This Short")}</svg>'
            f'<p class="spark-axis"><span>Posted</span><span>{age}</span></p>'
            f'<table class="sc-table"><tr><th></th><th scope="col">This Short</th><th scope="col">Typical</th></tr>'
            f'{rows}</table>{eng}</details>')


def formats_panel(scores: list[dict]) -> str:
    """The story formats side by side, as the pipeline picks them: each one's scored Shorts (3 days old or more),
    their median views a day as a bar against the best median, and testing until it has 3, or best for the top
    median among the formats past testing."""
    done = [s for s in scores if s["count"] >= 3]
    best = max(done, key=lambda s: s["median"])["format"] if done else None
    top = max((s["median"] for s in scores if s["median"] is not None), default=0) or 1
    rows = "".join(
        f'<li style="--n:{n}"><span class="fmt">{esc(s["label"])}</span><span class="bar" aria-hidden="true">'
        + ("" if s["median"] is None else f'<i style="width:{max(s["median"] / top, 0.02):.0%}"></i>')
        + f'</span><span class="nums"><b>{views_text(s["median"])}</b> a day · {s["count"]} scored</span>'
        + ('<span class="off">testing</span>' if s["count"] < 3 else
           '<span class="ok">best</span>' if s["format"] == best else "<span></span>") + "</li>"
        for n, s in enumerate(scores))
    return ('<section class="panel"><h2>Formats</h2><p class="hint">Each new Short uses a format. Each format gets 3 '
            'tries, then the best gets most new Shorts. A Short counts once it’s 3 days old.</p>'
            f'<ul class="formats">{rows}</ul></section>')


def channel_strip(ch: channels.Channel | None = None) -> str:
    """Home's top strip: the channel at a glance (views, the road to 10M, the top 3 Shorts with their outlier
    scores) from the cached feed, so home never waits on YouTube. Each channel shows its own; the full page, one
    click away, is Lantern Tales'."""
    ch = ch or channels.get(channels.DEFAULT)
    channel_id = analytics.configured_channel(ch.key)
    if not channel_id:
        return ""
    heading = '<a href="/analytics">Channel</a>' if ch.key == channels.DEFAULT else "Channel"
    vids = analytics.videos(channel_id=channel_id, cached_only=True)
    if not vids:
        return (f'<section class="strip" aria-label="Channel"><h2>{heading}</h2><p class="hint">'
                'Your Shorts’ views show here once one is public.</p></section>')
    s = analytics.summary(vids)
    share = min(1.0, s["views"] / 10_000_000)  # the true share, as asked; the analytics page's road steps by 10x
    usual = statistics.median(v["per_day"] for v in vids) or 1
    top = sorted(vids, key=lambda v: -v["per_day"])[:3]
    peak = top[0]["per_day"] or 1
    shorts = "".join(
        f'<li><a href="{esc(v["url"])}" target="_blank" rel="noopener" title="{esc(v["title"])}">{esc(v["title"])}</a>'
        f'{outlier(v["per_day"] / usual) if len(vids) > 1 else "<span></span>"}'
        f'<span class="bar" aria-hidden="true"><i style="width:{max(v["per_day"] / peak, 0.02):.0%}"></i></span>'
        f'<span class="nums"><b>{v["per_day"]:,.0f}</b>/day</span></li>' for v in top)
    if ch.key == channels.DEFAULT:
        heading = ('<a href="/analytics" title="Full analytics: formats, tips and each Short\'s scorecard">Channel'
                   '</a>')
    subs = analytics.subscribers(channel_id)
    subs = f' · <b>{esc(subs)}</b> subscriber{"" if subs == "1" else "s"}' if subs else ""
    return (f'<section class="strip" aria-label="Channel"><div class="strip-head"><h2>{heading}</h2>'
            f'<p><b>{s["views"]:,}</b> views · <b>{s["count"]}</b> Short{"" if s["count"] == 1 else "s"}{subs}</p>'
            f'<div class="mini-road" role="img" aria-label="{s["views"]:,} of 10,000,000 views"><i style="width:'
            f'{share:.2%}"></i><span class="road-lamp" style="left:{share:.2%}"></span></div>'
            f'<span class="meta">{share:.2%} of 10M to earn</span></div><ol class="strip-shorts">{shorts}</ol></section>')


def analytics_page() -> str:
    """The channel in one sentence, its road to 10M Shorts views on a log scale (each step ten times the last, so
    early progress shows), each Short's views a day as a bar, best first, and Gemini's ideas for what to make next,
    cached for the day. All from the channel's public feed."""
    vids = analytics.videos()
    s = analytics.summary(vids)
    ideas = analytics.suggest(vids, read(runner.NICHE).strip() or p.DEFAULT_NICHE)
    if vids:
        best, many = s["best"], s["count"] != 1
        lead = (f'Your {s["count"]} Short{"s have" if many else " has"} <b>{s["views"]:,}</b> public '
                f'view{"" if s["views"] == 1 else "s"}. <a href="{esc(best["url"])}" target="_blank" rel="noopener">'
                f'{esc(best["title"])}</a> leads with <b>{best["per_day"]:,.0f}</b> a day.')
        reach = min(1.0, math.log10(max(s["views"], 1)) / 7)
        marks = "".join(f'<li style="left:{math.log10(m) / 7:.1%}">{short_count(m)}</li>' for m in MILESTONES)
        goal = next((m for m in MILESTONES if m > s["views"]), MILESTONES[-1])
        road = (f'<section class="panel road"><h2>Road to 10M Shorts views</h2>'
                f'<div class="road-track" role="img" aria-label="{s["views"]:,} of 10,000,000 views">'
                f'<i style="width:{reach:.1%}"></i><span class="road-lamp" style="left:{reach:.1%}"></span>'
                f'<ol aria-hidden="true">{marks}</ol></div>'
                f'<p class="hint">Next stop: {goal:,} views. Shorts start earning once a channel has 10 million views '
                'in 90 days and 1,000 subscribers; each mark on this road is ten times the one before.</p></section>')
        top = max(v["per_day"] for v in vids) or 1
        usual = statistics.median(v["per_day"] for v in vids) or 1  # the outlier score's yardstick, as vidIQ's
        log, scores = analytics.history(), analytics.format_scores(vids)
        chips = {s["format"]: f'<span class="fmt">{esc(s["label"])}</span>' for s in scores}
        rows = "".join(
            f'<li style="--n:{n}"><span class="title-row"><a href="{esc(v["url"])}" target="_blank" rel="noopener">'
            f'{esc(v["title"])}</a>{chips.get(v.get("format"), "")}'
            f'{outlier(v["per_day"] / usual) if len(vids) > 1 else ""}</span>'
            f'<span class="bar" aria-hidden="true"><i style="width:{max(v["per_day"] / top, 0.02):.0%}"></i></span>'
            f'<span class="nums"><b>{v["per_day"]:,.0f}</b> a day · {v["per_day"] / 24:,.1f} VPH · {v["views"]:,} views'
            f' · {v["likes"]:,} likes · {v["published"].astimezone():%b %d}</span>'
            f'{scorecard(v, [o for o in vids if o is not v], log)}</li>'
            for n, v in enumerate(sorted(vids, key=lambda v: -v["per_day"])))
        stats = (f'<p class="lead">{lead}</p>{road}{formats_panel(scores)}'
                 '<section class="panel"><h2>Each Short, by views a day</h2>'
                 f'<ol class="bars">{rows}</ol><p class="hint">Views a day is views since posting, per day, so new and '
                 'old Shorts compare fairly. Public counts run a little behind YouTube Studio.</p></section>')
    else:
        stats = ('<p class="lead">No public Shorts yet. Once one is public, its views show here within the hour; '
                 'YouTube Studio has the live count.</p>')
    if ideas.get("error"):
        nxt = f'<p class="alert">Couldn’t get ideas from Gemini: {esc(ideas["error"])}. Reload to try again.</p>'
    else:
        tips = "".join(f"<li>{esc(t)}</li>" for t in ideas["tips"])
        topics = "".join(f'<li>{esc(t)}<input type="hidden" name="topic{n}" value="{esc(t)}"></li>'
                         for n, t in enumerate(ideas["topics"][:10]))
        nxt = (f'<h3>What works</h3><ul class="ideas">{tips}</ul>'
               f'<form method="post" action="/analytics/topics"><h3>Make next</h3><ol class="ideas">{topics}</ol>'
               '<div class="actions"><button class="primary">Add these to Up next</button></div></form>'
               if topics else f'<h3>What works</h3><ul class="ideas">{tips}</ul>')
    return page(f'<h1>Analytics</h1><div class="report">{stats}<section class="panel"><h2>What to make next</h2>'
                f'<p class="hint">Gemini reads the numbers above once a day.</p>{nxt}</section></div>', title="Analytics")


def settings_page(error: str = "", saved: bool = False, images_saved: bool = False) -> str:
    """Scene images (who draws them) for everyone; the password form too when one is set."""
    ready, current = local_images_ready(), p.image_mode()
    choices = "".join(f'<label class="choice"><input type="radio" name="images" value="{m}"'
                      f'{" checked" if m == current else ""}{"" if ready or m == "cloud" else " disabled"}>'
                      f'{esc(text)}</label>' for m, text in IMAGE_CHOICES.items())
    after = ('<p class="notice after">Saved. The next scene image uses it.</p>' if images_saved else "" if ready else
             '<p class="hint after">This PC needs its image tools first: see "Images on this PC" in the README.</p>')
    body = ('<form class="panel login" method="post" action="/settings/images"><h1>Settings</h1>'
            f'<fieldset class="choices"><legend>Scene images: who draws them</legend>{choices}</fieldset>{after}'
            '<div class="actions"><button class="primary">Save</button></div></form>')
    if os.environ.get("DASHBOARD_PASSWORD"):
        note = (f'<p class="alert after">{esc(error)}</p>' if error else
                '<p class="notice after">Password changed. Every other device is signed out.</p>' if saved else "")
        body += ('<form class="panel login" method="post" action="/settings"><h2>Password</h2>'
                 '<p class="hint">Change the dashboard password. Every other device is signed out.</p>'
                 '<label for="current">Current password</label>'
                 '<input id="current" type="password" name="current" required autocomplete="current-password">'
                 '<label for="new">New password</label>'
                 '<input id="new" type="password" name="new" required minlength="12" autocomplete="new-password">'
                 '<label for="again">New password again</label>'
                 '<input id="again" type="password" name="again" required minlength="12" autocomplete="new-password">'
                 f'{note}<div class="actions"><button class="primary">Change password</button></div></form>')
    posted = sum(p.get_status(j) == "done" for j in runner.jobs())
    body += (f'<section class="panel login"><h2>Archive</h2><p class="hint">Posted videos, {posted} now. Each is '
             f'deleted {runner.ARCHIVE_DAYS} days after you mark it posted.</p>'
             '<div class="actions"><a class="btn" href="/archive">Open the archive</a></div></section>')
    return page(body, title="Settings")


def archive_page() -> str:
    """Posted videos, newest first, each with the day it will be deleted."""
    done = sorted((j for j in runner.jobs() if p.get_status(j) == "done"), key=runner.posted_at, reverse=True)
    cards = []
    for job in done:
        gone = date.fromtimestamp(runner.posted_at(job) + runner.ARCHIVE_DAYS * 86400).strftime("%b %d").replace(" 0", " ")
        cards.append(card(job, *stage(job)).replace('<p class="meta">', f'<p class="meta">Deleted {gone} · ', 1))
    body = (f'<p class="hint">Posted videos stay here {runner.ARCHIVE_DAYS} days after you mark them posted, then '
            'they are deleted, files and all. Open one to download it again.</p>'
            + (f'<ul class="cards">{"".join(cards)}</ul>' if cards else '<p class="empty">Nothing posted yet.</p>'))
    return page(f'<a class="back" href="/settings">Settings</a><h1>Archive</h1>{body}', title="Archive")


def page(body: str, refresh: int = 0, title: str = "", nav: bool = True) -> str:
    meta = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""
    name = f"{esc(title)} · Shorts Studio" if title else "Shorts Studio"
    kits = ('<a class="nav" href="https://onedrive.live.com/" target="_blank" rel="noopener" title="Shorts Studio '
            'folder: each finished video, thumbnail and post text">OneDrive</a>' if nav and runner.kit_dir() else "")
    links = '<a class="nav" href="/office">Office</a><a class="nav" href="/settings">Settings</a>'
    access = ('<span class="local">Local · only this PC can open it</span>' + kits + (
                  links if nav else "") if not os.environ.get("DASHBOARD_PASSWORD")
              else '<span class="local">Private · password protected</span>' + kits + (
                  links +
                  '<form method="post" action="/logout"><button class="small">Log out</button></form>' if nav else ""))
    switch = ('<nav class="chan" aria-label="Channel">' + "".join(
        f'<form method="post" action="/channel"><input type="hidden" name="key" value="{c.key}">'
        f'<button{" aria-current=\"true\"" if c.key == selected().key else ""}>{esc(c.name)}</button></form>'
        for c in channels.CHANNELS.values()) + '</nav>') if nav else ""
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<title>{name}</title><meta name="viewport" content="width=device-width, initial-scale=1">{meta}'
            f'<style>{CSS}</style></head><body>{SPRITE}<header class="top"><div class="top-in">'
            f'<a class="brand" href="/">{LAMP}Shorts Studio</a>'
            f'{switch}{access}</div></header>'
            f'<main class="wrap">{body}</main><script>{COPY_JS}</script></body></html>')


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


RENDER_SECONDS = 40  # Whisper, the zoom clips and the join, before the whooshes: about 40 s on this PC


def progress(job: Path) -> int | None:
    """A rough share of a story video made, 0-100, for the % on cards and the job page; None for clip jobs.
    Images weigh most (about 90 s each on this PC), then the render, timed against its usual length."""
    status = p.get_status(job)
    if status in ("rendered", "done"):
        return 100
    if status == "drafted":
        return 5 if (job / "script.txt").exists() else 0
    if status == "script_ok":
        try:
            total = len(p._scenes(job)["scenes"])
        except (OSError, ValueError, KeyError):
            return 10  # no scenes yet
        return 15 + 45 * min(len(p.scene_images(job)), total) // total
    if status == "images_ok":
        step = current_step(job)
        for words, pct in (("Burning", 95), ("whoosh", 87)):  # Whisper now runs first, inside the timed part
            if words in step:
                return pct
        elapsed = time.time() - (job / "status").stat().st_mtime  # status turned images_ok as the render began
        return 60 + int(25 * min(1.0, elapsed / RENDER_SECONDS))
    return None


def working(job: Path) -> bool:
    """Busy on a step right now, not waiting its turn for the graphics card."""
    return runner.is_busy(job) and not current_step(job).startswith("Waiting")


def doing(job: Path) -> str:
    """A spinner while it works, then its % while unfinished: what the status line starts with."""
    pct = progress(job)
    spin = '<span class="spin" role="img" aria-label="Working"></span>' if working(job) else ""
    return spin + (f'<span class="pct">{pct}%</span>' if pct is not None and pct < 100 else "")


def bar(job: Path) -> str:
    pct = progress(job)
    return f'<progress class="bar" value="{pct}" max="100">{pct}%</progress>' if pct is not None and pct < 100 else ""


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


def approval(job: Path) -> str:
    """The approve button waiting on this job ('' if none): what Approve all presses for it."""
    status = p.get_status(job)
    if runner.is_busy(job):
        return ""
    if status == "drafted" and (job / "script.txt").exists():
        return "approve_script"
    return "approve_images" if status == "script_ok" and next_step(job) == "await_images" else ""


def tone(job: Path, state: str) -> str:
    """The colour a job's state reads in: you (amber), work (cyan), bad (coral), ok (posted) or off (rejected)."""
    return "bad" if flagged(job, state) else {"busy": "work", "you": "you", "done": "ok", "rejected": "off"}[state]


def step_text(job: Path, index: int) -> str:
    return "Rejected" if index < 0 else "Posted" if index > 5 else f"Step {index + 1} of 6: {stages(job)[index]}"


def day(job: Path) -> str:
    """'Oct 24' from a job named 2026-10-24-…"""
    try:
        return date.fromisoformat(job.name[:10]).strftime("%b %d").replace(" 0", " ")
    except ValueError:
        return job.name


def track(job: Path, index: int, state: str) -> str:
    segs = "".join("<i></i>" if i > index else f'<i class="{"done" if i < index else "now"}"></i>' for i in range(6))
    return f'<div class="track {tone(job, state)}" role="img" aria-label="{step_text(job, index)}">{segs}</div>'


def delete_form(job: Path) -> str:
    """<details> makes Delete a two-click action; with no script on the page, that is the confirm."""
    what = "including the source video" if clips.is_clip(job) else "including the video"
    return (f'<details class="del"><summary>Delete</summary><form method="post" action="/job/{job.name}/delete">'
            f'<p>Removes the job and all its files, {what}. This can\'t be undone.</p>'
            '<button class="quiet">Yes, delete</button></form></details>')


def card(job: Path, index: int, state: str, picked: bool | None = None) -> str:
    """One job on the board: its first scene (or a story/clip icon), title, status, six-step track and date.
    picked: None for no Select box, else whether the box starts ticked (Select all)."""
    kind, t = ("clip" if clips.is_clip(job) else "story"), tone(job, state)
    title = esc(read(job / "topic.txt") or job.name)
    cover, wide = job / "thumbnail.jpg", is_episode(job)  # a skit or an episode has no scene images: its thumbnail
    shots = ([] if kind == "clip" else ([cover] if cover.exists() else []) if is_skit(job) or wide else
             p.scene_images(job))
    cls, size = ("thumb wide", 'width="96" height="54"') if wide else ("thumb", 'width="54" height="96"')
    thumb = (f'<img class="{cls}" src="/files/{job.name}/{esc(shots[0].relative_to(job).as_posix())}'
             f'?v={shots[0].stat().st_mtime_ns}" '
             f'alt="" {size} loading="lazy">' if shots else
             f'<span class="{cls}"><svg class="ico" aria-hidden="true"><use href="#i-{kind}"/></svg></span>')
    step = f" · {stages(job)[index]} {index + 1}/6" if 0 <= index <= 5 else ""
    step += f" · Topic {score}%" if (score := p.viral(job)) is not None else ""
    delete = delete_form(job) if runner.allowed("delete", p.get_status(job)) and state != "busy" else ""
    pick = (f'<label class="pick"><input type="checkbox" form="pick" name="job:{job.name}" value="1" '
            f'aria-label="Select: {title}"{" checked" if picked else ""}>Select</label>') if picked is not None else ""
    foot = f'<div class="card-foot">{pick}{delete}</div>' if pick or delete else ""
    return (f'<li class="card{" off" if t == "off" else ""}" id="j-{job.name}"><a href="/job/{job.name}">{thumb}'
            '<div class="card-body">'
            f'<h3>{title}</h3><p class="state {t}">{doing(job) if t != "off" else ""}{esc(status_text(job))}</p>'
            f'{track(job, index, state)}<p class="meta">{kind_label(job)} · {day(job)}{step}</p>'
            f'</div></a>{foot}</li>')


def column(cid: str, title: str, rows: list, empty: str, extra: str = "", tools: str = "") -> str:
    count = f'<span class="count{" on" if cid == "turn" and rows else ""}">{len(rows)}</span>'
    body = f'<ul class="cards">{"".join(card(*r) for r in rows)}</ul>' if rows else f'<p class="empty">{empty}</p>'
    return (f'<section class="col" id="{cid}" aria-labelledby="h-{cid}"><div class="col-head">'
            f'<h2 id="h-{cid}">{title}</h2>{count}</div>{tools}{body}{extra}</section>')


def approve_all(names: list[str]) -> str:
    """Approves exactly the jobs this page showed, so one that lands after it loaded is never approved unseen."""
    hidden = "".join(f'<input type="hidden" name="job:{n}" value="1">' for n in names)
    return (f'<form class="bulk" method="post" action="/jobs">{hidden}<button class="primary small" name="do" '
            f'value="approve">Approve all {len(names)}</button><span class="hint">Scripts and images. '
            'Videos still wait for you to post.</span></form>')


def pick_bar(picked: bool) -> str:
    """Tick Done jobs (Select all is a link, since no script runs), then Regenerate or Delete them together."""
    toggle = '<a href="/#done">Clear</a>' if picked else '<a href="/?pick=all#done">Select all</a>'
    return (f'<form id="pick" class="bulk" method="post" action="/jobs">{toggle}'
            '<button class="small" name="do" value="regen" title="Start a fresh story from each ticked topic. '
            'Clips are skipped.">Regenerate</button>'
            '<details class="del"><summary>Delete</summary><div><p>Deletes every ticked job and all its files, '
            'videos included. This can\'t be undone.</p><button class="quiet small" name="do" value="delete">'
            'Yes, delete ticked</button></div></details></form>')


def queue(topics: str, daily: str, empty: str) -> str:
    """The daily topics as a list: title, hook and Gemini's virality guess; the first one starts next."""
    lines = [l.strip() for l in topics.splitlines() if l.strip()]  # numbered as runner._lines numbers them
    items = []
    for n, line in enumerate(lines):
        m = re.search(r"\s*\[(\d{1,3})% viral\]$", line)
        title, _, hook = (line[:m.start()] if m else line).partition(": ")
        label = f' aria-label="Start {esc(title)} now"' if n else ""
        start = (f'<form method="post" action="/topics/start"><input type="hidden" name="version" '
                 f'value="{fingerprint(topics)}"><input type="hidden" name="n" value="{n}">'
                 f'<button class="primary small"{label}>Start now</button>{channel_field()}</form>')
        # rows 2+ get the first row's Start now too, shown on hover (CSS), so the list stays clean
        when = f'<div class="when"><span>Up first</span>{start}</div>' if n == 0 else f'<div class="when go">{start}</div>'
        score = (f'<span class="score" title="Gemini\'s guess blended with Wikipedia lookups and the views of the top '
                 f'YouTube Shorts about it, not a promise">'
                 f'{m[1]}%</span>') if m else ""
        trash =(f'<form method="post" action="/topics/remove"><input type="hidden" name="version" '
                 f'value="{fingerprint(topics)}"><input type="hidden" name="n" value="{n}">'
                 f'<button class="icon" aria-label="Remove {esc(title)}" title="Remove">{TRASH}</button>{channel_field()}'
                 '</form>')
        items.append(f'<li><div><b>{esc(title)}</b>{f"<span class=hook>{esc(hook)}</span>" if hook else ""}{when}'
                     f'</div><div class="end">{score}{trash}</div></li>')
    return f'<ol class="queue">{"".join(items)}</ol>' if items else f'<p class="empty">{empty}</p>'


def topics_panel(ch: channels.Channel, nudge: bool = False) -> str:
    """The channel's Up next. nudge: Suggest is the primary action (an empty list, once the first-run panel has done
    its job)."""
    topics, lantern = read(runner.topics_path(ch.key)), ch.key == channels.DEFAULT
    daily = esc(os.environ.get("DAILY_TIME") or "09:00")
    error = runner.SUGGEST_ERROR.pop() if runner.SUGGEST_ERROR else ""  # shown once
    asking = runner.SUGGESTING.is_set()
    notes = f'<p class="alert after">{esc(error)}</p>' if error else ""
    after = ('<p class="notice after">Asking Gemini for 5 fresh topics. It takes a few seconds; this page updates by '
             'itself.</p>' if asking and not runner.FINDING else
             '<p class="hint after">Suggest asks Gemini for fresh true stories, best first, in a few seconds, '
             'with today\'s top Google searches in view. The % blends its guess with how often people look each '
             'story up on Wikipedia and how many views the top YouTube Shorts about it get. Not a promise.</p>'
             if lantern else '<p class="hint after">Suggest asks Gemini for fresh pranks in your niche, in a few '
                             'seconds.</p>')
    sunday = (" Sunday's 7 Shorts are made on GitHub with this PC off: see the repo's Releases page." if lantern
              else "")
    empty = f"No topics queued. Suggest a few, or type a {'story' if lantern else 'prank'} above to start it now."
    return (f'<section class="panel" id="topics" aria-labelledby="h-topics"><h2 id="h-topics">Up next</h2>'
            f'<p class="hint">Start now makes the first topic here.{sunday}</p>{notes}{queue(topics, daily, empty)}'
            f'<form method="post" action="/topics/suggest"><input type="hidden" name="version" '
            f'value="{fingerprint(topics)}"><div class="actions"><button{" class=\"primary\"" if nudge and not topics.strip() else ""} '
            'formaction="/topics/suggest"'
            f'{" disabled" if asking else ""}>{"Asking Gemini…" if asking else "Suggest 5 topics"}</button>'
            f'{"<button formaction=\"/topics/start_all\">Start all</button>" if topics.strip() else ""}</div>'
            f'{after}{channel_field()}</form></section>')


def clip_panel(error: str) -> str:
    """Clip mode starts from a video the user dropped into the inbox folder, never from a typed path or URL."""
    files = clips.inbox_files()
    body = (f'<p class="hint">Only footage a clipping campaign gave you. Put the video file in '
            f'<b class="path">{esc(clips.INBOX)}</b>, then <a href="/">refresh</a>.</p>')
    if error:
        body += f'<p class="alert after">{esc(error)}</p>'
    if files:
        options = "".join(f'<option value="{esc(f)}">{esc(f)}</option>' for f in files)
        body += ('<form class="after" method="post" action="/clips">'
                 f'<label for="source">Video</label><select id="source" name="source">{options}</select>'
                 '<label for="layout">Layout</label><select id="layout" name="layout">'
                 '<option value="fit">Fit: whole frame, blurred sides</option>'
                 '<option value="fill">Fill: crop the sides</option></select>'
                 '<label for="rules">Campaign rules (optional)</label>'
                 '<textarea id="rules" name="rules" rows="3" placeholder="What to clip, what is banned"></textarea>'
                 '<label for="extra">Add to every caption (optional)</label>'
                 '<input id="extra" type="text" name="extra" placeholder="#ad @creator">'
                 '<div class="actions"><button class="primary">Make clips</button></div></form>')
    ready = f"{len(files)} video{'s' if len(files) != 1 else ''} ready" if files else "From a campaign video"
    return (f'<details class="panel fold" id="clips"{" open" if files or error else ""}><summary><h2>New clips</h2>'
            f'<span class="hint">{ready}</span></summary>{body}</details>')


def home(clip_error: str = "", picked: bool = False, started: str = "", series_error: str = "") -> str:
    """The review board (Your turn, Working, Done) with New story on top and topics and clip mode in the rail.
    picked: Select all, every Done and Rejected job ticked. Only the selected channel's jobs and plans. started: the
    job Start now (or Make next episode) just made, whose card the topic flies into and which glows once.
    series_error: why Make next episode made nothing, in the Series panel."""
    ch = selected()
    arrive = (f'<style>@media (prefers-reduced-motion: no-preference) {{ .queue li:first-child {{ view-transition-name:'
              f' none; }} #j-{started} {{ view-transition-name: started; animation: arrived 0.9s ease-out both; }} }}'
              '</style>') if re.fullmatch(r"[a-z0-9-]+", started) and (p.JOBS / started).is_dir() else ""
    rows = [(j, *stage(j)) for j in runner.jobs()[::-1] if channels.job_channel(j).key == ch.key]
    group = lambda *states: [r for r in rows if r[2] in states]  # noqa: E731
    rejected = [(*r, picked) for r in group("rejected")]
    finished: list = []  # posted videos live in the archive (Settings)
    folded = (f'<details class="folded"{" open" if picked else ""}><summary>Rejected <span class="count">'
              f'{len(rejected)}</span></summary><ul class="cards">{"".join(card(*r) for r in rejected)}</ul></details>'
              ) if rejected else ""
    turn = group("you", "stalled", "error")
    approvable = [j.name for j, *_ in turn if approval(j)]
    board = (column("turn", "Your turn", turn,
                    "Nothing to review. Finished videos land here for one look before you post.",
                    tools=approve_all(approvable) if len(approvable) > 1 else "")
             + column("busy", "Working", group("busy"),
                      "Nothing running. A story runs here by itself from script to video, captions included.")
             + column("done", "Done", finished, 'Posted videos move to the <a href="/archive">archive</a>.', folded,
                      tools=pick_bar(picked) if finished or rejected else ""))
    lantern = ch.key == channels.DEFAULT  # Find best and clips are Lantern's for now
    board = f'<div class="board">{board}</div>' if rows or not lantern else first_run()
    rail = (niche_panel(ch) + series_panel(ch, series_error) + topics_panel(ch, nudge=bool(rows)) + rivals_panel(ch)
            + (clip_panel(clip_error) if lantern else ""))
    # No auto-refresh on home, since it would wipe half-typed input; the exception is the few seconds Gemini suggests
    # topics or works on this channel's next season.
    return page(f'{arrive}<h1 class="sr">Jobs</h1><div class="studio"><div>{channel_strip(ch)}'
                f'{start_form(ch)}{board}</div>'
                f'<aside class="rail" aria-label="Plan">{rail}</aside></div>',
                # never on a POST's answer (series_error's 409): it would reload as a GET of the POST's address
                refresh=3 if (runner.SUGGESTING.is_set() or ch.key in runner.SEASON_WORK) and not series_error else 0)


def start_form(ch: channels.Channel) -> str:
    """New story: Start story takes the text as the topic; Find best takes it as a theme and picks the story.
    Roommate Wars: the same for a skit, with Gemini picking the prank (no Wikipedia check)."""
    what = "story" if ch.key == channels.DEFAULT else "skit"
    how = ("Gemini lists candidates, Wikipedia checks each one and counts how often people look it up." if what ==
           "story" else "Gemini lists candidate pranks, best first.")
    asking, finding = runner.SUGGESTING.is_set(), (runner.FINDING or [""])[0]
    error = runner.FIND_ERROR.pop() if runner.FIND_ERROR else ""  # shown once
    note = (f'<p class="notice start-note">Finding the best “{esc(finding)}” {what}. {how} The best one starts by '
            'itself and the rest join Up next. This page updates by itself.</p>' if finding else
            f'<p class="alert start-note">{esc(error)}</p>' if error else "")
    label = "Finding…" if finding else "Gemini busy…" if asking else "Find best"
    hint = "A story, a theme" if what == "story" else "A prank, a theme"
    return (f'<form class="start" method="post" action="/new"><label for="topic">New {what}</label>'
            '<input id="topic" type="text" name="topic" required '
            f'placeholder="{hint}, or nothing for the best in your niche">'
            f'<button class="primary">Start {what}</button>'  # first, so Enter starts the typed one
            f'<button title="Finds the best {what} in the typed theme, or in your channel niche when the box is empty, '
            'and starts it" formaction="/find" formnovalidate'  # formnovalidate: an empty box means "my niche"
            f'{" disabled" if asking else ""}>{label}</button>{channel_field()}</form>{note}')


def first_run() -> str:
    """The board before any job exists: one way in, instead of three empty columns."""
    busy = " disabled" if runner.SUGGESTING.is_set() else ""
    return ('<section class="panel first-run" aria-labelledby="h-first"><h2 id="h-first">Make your first Short</h2>'
            '<p>Set your channel niche, then let Find best pick the story people search for most in it. '
            'It runs by itself to the finished video, captions and all, and stops once for you to watch, '
            'revise and post.</p>'
            f'<form method="post" action="/find"><button class="primary"{busy}>Find the best story in my niche</button>'
            f'{channel_field()}</form><p class="hint">Or type a story or a theme above, or press Start now in Up next.</p></section>')


def rivals_panel(ch: channels.Channel) -> str:
    """Rising in your niche: other channels' Shorts from this week with the most views a day (analytics.rivals,
    cached, so home never waits), to see what works right now. Nothing until the channel is connected or the first
    look is in."""
    shorts = analytics.rivals(ch.key)[:5] if analytics.configured_channel(ch.key) else []
    if not shorts:
        return ""
    rows = "".join(f'<li><a href="{esc(r["url"])}" target="_blank" rel="noopener">{esc(r["title"])}</a>'
                   f'<span class="meta">{esc(r["channel"])} · <b>{r["per_day"]:,.0f}</b>/day</span></li>' for r in shorts)
    return ('<section class="panel" aria-labelledby="h-rivals"><h2 id="h-rivals">Rising in your niche</h2>'
            f'<ol class="rivals">{rows}</ol><p class="hint">Other channels’ Shorts from this week with the most views a '
            'day. Make your own take on what works; never copy one.</p></section>')


def niche_panel(ch: channels.Channel) -> str:
    """The channel's niche: what Suggest, Find best and so the daily topics stick to; a skit's script, for skits.
    runner.weekly_niches rewrites it every Monday; an edit saved here stands until then."""
    lantern = ch.key == channels.DEFAULT
    last = runner.niche_updated().get(ch.key)
    last = f"; last on {date.fromisoformat(last):%b %d}".replace(" 0", " ") if last else ""
    return ('<section class="panel niche" aria-labelledby="h-niche"><h2 id="h-niche">Channel niche</h2>'
            '<form method="post" action="/niche">'
            '<textarea id="niche" name="niche" rows="4" maxlength="200" aria-labelledby="h-niche" '
            f'placeholder="{esc(p.DEFAULT_NICHE if lantern else skit.DEFAULT_NICHE)}">'
            f'{esc(read(runner.niche_path(ch.key)).strip())}</textarea>'
            f'<div class="actions"><button class="small">Save niche</button></div>{channel_field()}</form>'
            f'<p class="hint">{"Suggest, Find best and the daily topics stick" if lantern else "Every skit sticks"} '
            'to this. Empty means the default above.</p>'
            f'<p class="hint">Updated by itself every Monday from your numbers and this week\'s trends{last}. '
            'Your own edit stands until then.</p></section>')


def season_on(key: str) -> bool:
    """A season is being made on the channel, or its seasons can't be read (the panel says why): no new one now."""
    try:
        return series.current(key) is not None
    except (OSError, ValueError, KeyError):
        return True


def series_panel(ch: channels.Channel, error: str = "") -> str:
    """_series_panel, or a note when the channel's season or premises file has the wrong shape: home never fails."""
    try:
        return _series_panel(ch, error)
    except Exception as e:  # e.g. a season.json whose episodes aren't a list, a premises file of strings
        return ('<section class="panel series" id="series" aria-labelledby="h-series"><h2 id="h-series">Series</h2>'
                f'<p class="alert after">Can\'t read this channel\'s seasons: {esc(repr(e))}</p></section>')


def _series_panel(ch: channels.Channel, error: str = "") -> str:
    """The channel's season of long-form episodes. One being made: its title, "Ep. 2 of 6 · Day 5-11", the story so
    far (its last summary) and Make next episode. None: New season, then Gemini's 3 ideas to pick from; while Gemini
    works on one (runner.SEASON_WORK) the page updates by itself. Each form carries a version, so a double press or a
    page the panel has moved past changes nothing."""
    key, lantern = ch.key, ch.key == channels.DEFAULT
    error = error or runner.SEASON_ERROR.pop(key, "")  # shown once
    note = f'<p class="alert after">{esc(error)}</p>' if error else ""
    head = '<section class="panel series" id="series" aria-labelledby="h-series"><h2 id="h-series">Series</h2>'
    try:
        folder = series.current(key)
        season = series.load(folder) if folder else None
    except (OSError, ValueError, KeyError) as e:  # a broken season.json never takes home down
        return f'{head}<p class="alert after">Can\'t read this channel\'s seasons: {esc(e)}</p></section>'
    if season:
        eps = season["episodes"]
        where = f'Ep. {len(eps)} of {season["episodes_planned"]}' + (f' · {eps[-1]["day_range"]}' if eps else "")
        return (f'{head}<div class="season"><h3>{esc(season["title"])}</h3><p class="meta">{esc(where)}</p>'
                f'<p class="hint">{esc(eps[-1]["summary"] if eps else season["premise"])}</p></div>{note}'
                f'<form method="post" action="/series/next"><input type="hidden" name="version" '
                f'value="{fingerprint(folder.name)}"><div class="actions"><button>Make next episode</button></div>'
                f'{channel_field()}</form></section>')
    if key in runner.SEASON_WORK:
        title = runner.SEASON_WORK[key]
        doing = (f"Writing the season… Gemini plans “{esc(title)}”: its episodes, cast and places, in about a "
                 "minute." if title else "Asking Gemini for 3 season ideas. It takes a few seconds;")
        return f'{head}<p class="notice after">{doing} This page updates by itself.</p></section>'
    picks = runner.premises(key)
    version = f'<input type="hidden" name="version" value="{fingerprint(read(runner.premises_path(key)))}">'
    rows = "".join(f'<li><b>{esc(s["title"])}</b><span class="meta">{esc(s["premise"])}</span>'
                   f'<form method="post" action="/series/new">{version}<input type="hidden" name="pick" value="{i}">'
                   f'<button class="small" aria-label="Make this season: {esc(s["title"])}">Make this season</button>'
                   f'{channel_field()}</form></li>' for i, s in enumerate(picks))
    what = ("“Survive the …”, a legend lived by you" if lantern else "a “Prank War” between the cast")
    hint = ("Pick one: Gemini plans its episodes, cast and places." if picks else
            f"Long episodes of 8 to 10 minutes, 6 to 8 a season: {what}. Each episode also gives 2 or 3 Shorts that "
            "point to it.")
    return (f'{head}<p class="hint">{hint}</p>' + (f'<ol class="rivals">{rows}</ol>' if rows else "") + note
            + f'<form method="post" action="/series/propose">{version}<div class="actions"><button'
            f'{" class=\"small\"" if picks else ""}>{"Other ideas" if picks else "New season"}</button></div>'
            f'{channel_field()}</form></section>')


def scene_grid(job: Path, edit: bool = True) -> str:
    """Each scene's image, narration and (edit) prompt with Redo image; read-only while images are still drawn."""
    images = {i.stem: i for i in p.scene_images(job)}
    cards = []
    for n, scene in enumerate(p._scenes(job)["scenes"], 1):
        img = images.get(f"{n:02d}")
        pic = (f'<img src="/files/{job.name}/scenes/{esc(img.name)}?v={img.stat().st_mtime_ns}" alt="Scene {n}">'
               if img else "")
        form = (f'<form method="post" action="/job/{job.name}/regen"><input type="hidden" name="n" value="{n}">'
                f'<label for="prompt{n}">Image prompt</label>'
                f'<textarea id="prompt{n}" name="prompt" rows="5">{esc(scene["image_prompt"])}</textarea>'
                '<div class="actions"><button>Redo image</button></div></form>' if edit else
                "" if img else '<p class="hint">Not drawn yet.</p>')
        cards.append(f'<article class="panel shot">{pic}<h3>Scene {n}</h3><p class="narr">{esc(scene["narration"])}</p>'
                     f'{form}</article>')
    return f'<div class="grid">{"".join(cards)}</div>'


def thumb_panel(job: Path, data: dict) -> str:
    """The Short's thumbnail: one of its scenes with 2-4 big words, remade in a second, downloaded for posting."""
    thumb = job / "thumbnail.jpg"
    pic = (f'<img src="/files/{job.name}/thumbnail.jpg?v={thumb.stat().st_mtime_ns}" alt="Thumbnail" width="180" '
           'height="320">' if thumb.exists() else '<p class="empty">No thumbnail yet. Pick a scene and press Make '
                                                  'thumbnail.</p>')
    options = "".join(f'<option value="{n}">Scene {n}: {esc(" ".join(s["narration"].split()[:6]))}…</option>'
                      for n, s in enumerate(data["scenes"], 1))
    save = (f'<a class="btn" href="/files/{job.name}/thumbnail.jpg" download="{p.slugify(data["title"])}-thumbnail.jpg">'
            'Download thumbnail</a>') if thumb.exists() else ""
    return (f'<section class="panel cover"><div>{pic}</div>'  # not .thumb: that is the cards' 54 px box
            f'<form method="post" action="/job/{job.name}/thumbnail"><h2>Thumbnail</h2>'
            f'<label for="tscene">Scene</label><select id="tscene" name="scene">{options}</select>'
            '<label for="ttext">Big words (2 to 4)</label>'
            f'<input id="ttext" type="text" name="text" maxlength="60" value="{esc(p.thumbnail_text(job))}">'
            f'<div class="actions"><button>Make thumbnail</button>{save}</div>'
            '<p class="hint">Set it as the Short\'s thumbnail when you post. Scene 1 is written to stop the scroll.</p>'
            '</form></section>')


def downloads(job: Path) -> str:
    """Download buttons for the finished work: the video itself, and everything as one zip."""
    links = []
    if (job / "video.mp4").exists():
        name = (p.slugify(p.post_title(job)) if (job / "scenes.json").exists() else
                p.slugify(skit.load(job)["title"]) if (job / "skit.json").exists() else job.name)
        links.append(f'<a class="btn" href="/files/{job.name}/video.mp4" download="{name}.mp4">Download video</a>')
    links.append(f'<a class="btn" href="/job/{job.name}/assets.zip">Download all (zip)</a>')
    return f'<div class="actions downloads">{"".join(links)}</div>'


def assets_zip(job: Path) -> bytes | None:
    """Everything made for the post: the video (or the kept clips), images and script, and post.txt with the title
    and caption to paste. None when nothing is finished yet."""
    files, post = runner.kit(job)  # the same kit the phone copy gets, plus the script and images
    if not files:
        return None
    if not clips.is_clip(job):
        files += [f for f in (job / "script.txt", *p.scene_images(job)) if f.exists()]
    buf = io.BytesIO()  # ponytail: built in memory, fine for one Short's few tens of MB
    with zipfile.ZipFile(buf, "w") as z:  # stored, not deflated: video and images are compressed already
        for f in files:
            z.write(f, f.relative_to(job).as_posix())
        z.writestr("post.txt", post)
    return buf.getvalue()


def post_panel(job: Path, data: dict) -> str:
    """The video beside the two things to paste: the title, and one description block (text, hashtags and credits),
    both editable and each with its own Copy button."""
    title, text = data["title"].strip(), p.caption(job)
    words = len(re.sub(r"#\w+", "", text.split("\n\nVoice:")[0]).split())  # the description itself, not tags/credits
    return (f'<section class="panel watch"><div>{video(job)}{downloads(job)}</div>'
            f'<form method="post" action="/job/{job.name}/save_post"><h2>Ready to post</h2>'
            f'{copy_label("title", "Title")}'
            f'<input id="title" type="text" name="title" required maxlength="100" value="{esc(p.posted_title(job))}">'
            f'{checks(title)}'
            f'{copy_label("post", "Description")}'
            f'<textarea id="post" name="description" rows="14">{esc(text)}</textarea>'
            f'<p class="meta words after">{words} words · aim for 30–60: short and catchy, the name first</p>{pinned(job)}'
            '<div class="actions"><button class="small">Save text</button>'
            f'<button class="small" formaction="/job/{job.name}/describe">Rewrite description</button></div>'
            f'{ad_check(title, text, p.narration_text(job))}'
            f'<p class="notice">{esc(REMINDER)}</p><p class="hint after">{best_time()}</p></form></section>')


def youtube_link(job: Path) -> str:
    """The uploaded video's address (youtube.txt; an episode's is a watch link), only if it is one: it goes into an
    href."""
    link = read(job / "youtube.txt").strip()
    return link if re.fullmatch(r"https://youtube\.com/(shorts/|watch\?v=)[\w-]+", link) else ""


def style_panel(job: Path, data: dict) -> str:
    """The images' look: the channel's 2D style (style.txt) in a palette that fits this story, all redrawable."""
    return (f'<form class="panel" method="post" action="/job/{job.name}/restyle"><h2>Image style</h2>'
            '<p class="hint">Every scene is drawn in the channel\'s 2D animated style; the colors follow this story.</p>'
            '<label class="after" for="palette">Color palette</label>'
            f'<input id="palette" type="text" name="palette" maxlength="80" value="{esc(data.get("palette", ""))}" '
            'placeholder="like cold moonlit blue">'
            '<div class="actions"><button>Redo all images</button></div>'
            '<p class="hint after">Draws every scene again, then the video, in a few minutes. The voice stays, and the '
            'current video stays postable until the new one is done.</p>'
            '</form>')


def copy_label(target: str, text: str) -> str:
    """A field's label with its Copy button: one tap puts the field's text on the clipboard (COPY_JS)."""
    return (f'<div class="copy-row"><label for="{target}">{text}</label>'
            f'<button type="button" class="copy" data-copy="{target}">Copy</button></div>')


def best_time() -> str:
    """When US viewers are on (7-9 PM in New York) in this PC's own time; it follows either side's clock changes."""
    ny = datetime.now(ZoneInfo("America/New_York")).replace(hour=19, minute=0, second=0, microsecond=0)
    clock = lambda t: f"{t.hour % 12 or 12} {'AM' if t.hour < 12 else 'PM'}"  # noqa: E731
    return (f"Best time to post: {clock(ny.astimezone())}–{clock((ny + timedelta(hours=2)).astimezone())} your "
            "time (7–9 PM in New York), when US viewers are on.")


def script_panel(job: Path) -> str:
    """The narration's words; Remake makes scenes, images, voice and video again from the edited script."""
    if not (job / "script.txt").exists():
        return ""
    script = read(job / "script.txt")
    return (f'<form class="panel script" method="post" action="/job/{job.name}/revise_script">'
            '<div class="script-head"><h2>Script</h2><p class="hint">Change the words, then Remake: new scenes, '
            'images, voice and video from this script, in a few minutes. It replaces the current video.</p></div>'
            f'<textarea name="script" rows="12" aria-label="Script">{esc(script)}</textarea>'
            f'<div class="words"><p class="meta">{len(script.split())} words · aim for 60–75</p>{ad_check(script)}'
            '<div class="actions"><button>Remake from this script</button></div></div></form>')


def check_list(items: list[tuple[bool, str]], form: str = "") -> str:
    """(passed, message) checks: passed ones quiet, the ones to fix in amber, form (Fix all) on the first of those."""
    first = next((i for i, (ok, _) in enumerate(items) if not ok), None)
    return '<ul class="checks">' + "".join(
        f'<li{"" if ok else " class=fix"}>{esc(msg)}{form if i == first else ""}</li>'
        for i, (ok, msg) in enumerate(items)) + "</ul>"


def checks(title: str, searched: bool = True) -> str:
    """The title's packaging checks under its field. A skit's title is a gag, not a search, so it skips the name check."""
    return check_list([c for i, c in enumerate(p.title_checks(title)) if searched or i != 1])


def viral_panel(job: Path) -> str:
    """The finished Short's chance before posting: the topic's score and the checks a creator can still fix."""
    how = ("Half the topic's score when it started, half these checks." if p.viral(job) is not None else
           "These checks alone: this topic started without a score.")
    results = p.viral_checks(job)
    script = any(not ok and part == "script" for (ok, _), part in zip(results, p.CHECK_PARTS))
    return (f'<section class="panel viral"><h2>Viral check <span class="score">{p.viral_score(job)}%</span></h2>'
            f'<p class="hint">A guess before posting. {how} The real numbers come from YouTube Studio once '
            'it is up. Fix all fixes every failing check in one go with Gemini: '
            + ('the script is rewritten and this video is made again (new scenes, images, voice, video, title and '
               'description), about 20 minutes.' if script else 'the title and description, in seconds.')
            + f'</p>{check_list(results, fix_all(job))}</section>')


def fix_all(job: Path) -> str:
    """The one Fix all button of a story's or an episode's checks (runner.rework, runner.rework_episode)."""
    return f'<form method="post" action="/job/{job.name}/rework"><button class="small">Fix all</button></form>'


BY_DESIGN = (1, 2, 4)  # skit_checks' Reveal, Subscribe and Length: an episode's Short is cut before its reveal and
# ends on the episode's card, so they fail by design


def skit_panels(job: Path, data: dict, rework: bool) -> str:
    """A skit's checks, with Rework script on the first failing one (rework: it may run now), then each line as
    who: say, with its face, action and tone. A Short cut from an episode leaves out the checks it fails by design."""
    results = skit.skit_checks(data)
    if (job / "from_episode.json").exists():
        results = [c for i, c in enumerate(results) if i not in BY_DESIGN]
    form = (f'<form method="post" action="/job/{job.name}/rework_skit"><button class="small">Rework script</button>'
            '</form>') if rework else ""
    lines = "".join(f'<li><b>{esc(l["who"])}:</b> {esc(l["say"])}<span class="meta">'
                    + " · ".join(esc(x) for x in (l.get("face"), l.get("do"), l.get("tone"),
                                                  "reveal" if l.get("reveal") else "") if x and x != "none")
                    + "</span></li>" for l in data["lines"])
    return (f'<section class="panel viral"><h2>Skit check <span class="score">{sum(ok for ok, _ in results)}/'
            f'{len(results)}</span></h2><p class="hint">The Short\'s rules, judged on the script\'s words.'
            + (' Rework script asks Gemini to fix every failing check at once, then makes the voices and the video '
               'again.' if rework else "") + f'</p>{check_list(results, form)}</section>'
            f'<section class="panel"><h2>Script</h2><ol class="lines">{lines}</ol></section>')


def skit_post_panel(job: Path, data: dict) -> str:
    """A skit's video and downloads beside its title and description to copy, then its code-drawn thumbnail."""
    thumb = job / "thumbnail.jpg"
    cover = (f'<section class="panel cover"><div><img src="/files/{job.name}/thumbnail.jpg?v={thumb.stat().st_mtime_ns}"'
             ' alt="Thumbnail" width="180" height="320"></div><div><h2>Thumbnail</h2><p class="hint">Drawn from the '
             'skit\'s big words. Set it as the Short\'s thumbnail if you post by hand.</p><div class="actions">'
             f'<a class="btn" href="/files/{job.name}/thumbnail.jpg" download="{p.slugify(data["title"])}-thumbnail.jpg">'
             'Download thumbnail</a></div></div></section>') if thumb.exists() else ""
    return (f'<section class="panel watch"><div>{video(job)}{downloads(job)}</div><div><h2>Ready to post</h2>'
            f'{copy_label("title", "Title")}<input id="title" type="text" readonly value="{esc(p.posted_title(job))}">'
            f'{checks(data["title"], searched=False)}{copy_label("post", "Description")}'
            f'<textarea id="post" readonly rows="8">{esc(p.caption(job))}</textarea>{pinned(job)}'
            f'<p class="hint after">{best_time()}</p></div></section>{cover}')


def pinned(job: Path) -> str:
    """The comment to post first under the video and pin (runner.pin_comment), with its Copy button; nothing until
    Gemini has written it."""
    comment = read(job / "comment.txt").strip()
    return (f'{copy_label("comment", "Pinned comment")}<textarea id="comment" readonly rows="2">{esc(comment)}</textarea>'
            '<p class="hint">Post it as the first comment from the channel, then pin it.</p>') if comment else ""


END_SCREEN = "End screen: in Studio, Editor → End screen → Import from video"  # the one step YouTube's API can't do


def episode_panels(job: Path, status: str) -> list[str]:
    """A long-form episode's page once Gemini has written it: its 16:9 video beside the post to copy (the title, and
    the description with its chapters), then, while it can still be fixed, its checks with one Fix all; its chapters
    with their times once its voices are made, and the Shorts cut from it. Once it is up, the end-screen step."""
    script = job / episode.SCRIPT
    if not script.exists():
        return []
    ep = json.loads(script.read_text(encoding="utf-8"))
    _, season = series.season_of(job)
    times = episode_video.voice_times(job, ep)
    out = ([] if not (job / "video.mp4").exists() else [episode_post_panel(job, status)]
           if status in ("rendered", "done") else  # rejected: its video, nothing to post
           [f'<section class="panel solo">{video(job)}{downloads(job)}</section>'])
    if status == "rendered":  # the review, on the voices' real lengths, as Fix all judges it
        n = json.loads((job / "episode.json").read_text(encoding="utf-8"))["n"]
        # A page never asks Gemini: the facts' verdict is the one advance or Fix all saved (runner.FACTS).
        results = episode.episode_checks(ep, {**season, "source": ""}, n,
                                         [end - start for start, end in times] if times else None)
        if season.get("source"):
            try:
                results.append(tuple(json.loads((job / runner.FACTS).read_text(encoding="utf-8"))))
            except (OSError, ValueError):
                results.append((False, "Facts: not checked yet; Fix all checks them"))
        fix = "" if (job / "youtube.txt").exists() else fix_all(job)  # up already: never made again
        out.append('<section class="panel viral"><h2>Episode check <span class="score">'
                   f'{sum(ok for ok, _ in results)}/{len(results)}</span></h2><p class="hint">The episode\'s rules, '
                   'judged on its script. Fix all asks Gemini to rewrite it so every failing check passes, then checks '
                   'its facts and makes its voices, video and Shorts again; its unposted Shorts are rejected.</p>'
                   f'{check_list(results, fix)}</section>')
    if times:
        rows = "".join(f'<li><span class="t">{int(t) // 60:02d}:{int(t) % 60:02d}</span>{esc(name)}</li>'
                       for t, name in episode_video.chapter_marks(ep, times))
        out.append('<section class="panel"><h2>Chapters</h2><p class="hint">From the voices\' real times, as the '
                   'description gives them to YouTube.</p>' + (f'<ol class="chapters">{rows}</ol>' if rows else
                   '<p class="empty">None: YouTube shows chapters only when there are 3 or more, each 10 s or '
                   'longer.</p>') + '</section>')
    shorts = [j for j in runner.jobs() if from_episode(j).get("episode_job") == job.name]
    out.append('<section class="panel"><h2>Shorts from this episode</h2>' + (
        f'<ul class="cards shorts">{"".join(card(j, *stage(j)) for j in shorts)}</ul>' if shorts else
        '<p class="empty">None yet: 2 or 3 are cut once its video is made, each sending viewers here.</p>')
        + '</section>')
    return out


def episode_post_panel(job: Path, status: str) -> str:
    """The episode's 16:9 video and thumbnail beside its title and description to copy; once it is up, the
    end-screen step for Studio instead of the posting reminder."""
    up, thumb = status == "done" or bool(youtube_link(job)), job / "thumbnail.jpg"
    pic = (f'<img src="/files/{job.name}/thumbnail.jpg?v={thumb.stat().st_mtime_ns}" alt="Thumbnail" width="1280" '
           'height="720">' if thumb.exists() else "")
    step = (f'<p class="notice">{esc(END_SCREEN)}. YouTube\'s API can\'t set it; the video\'s last 15 s leave room '
            'for it.</p>' if up else f'<p class="notice">{esc(REMINDER)}</p><p class="hint after">{best_time()}</p>')
    return (f'<section class="panel watch wide"><div>{video(job)}{pic}{downloads(job)}</div>'
            f'<div><h2>{"Posted" if up else "Ready to post"}</h2>'
            f'{copy_label("title", "Title")}<input id="title" type="text" readonly value="{esc(p.posted_title(job))}">'
            f'{copy_label("post", "Description")}'
            f'<textarea id="post" readonly rows="14">{esc(p.caption(job))}</textarea>'
            f'{pinned(job)}{step}</div></section>')


def upload_offer(job: Path, actions: list[str], work: list[str]) -> None:
    """Upload to YouTube once the job's channel is connected; until then, how to connect it."""
    ch = channels.job_channel(job)
    if not token_path(ch).exists():
        flag = "" if ch.key == channels.DEFAULT else f" --channel {ch.key}"
        work.insert(0, '<p class="hint">Connect YouTube once to upload from here, on any device: on the '
                       rf'PC run <b>.venv\Scripts\python uploader.py{flag}</b> (README step 9).</p>')
    elif not p.uploaded(job):  # an episode whose playlist add failed too: the press only adds it
        actions.insert(0, button(job, "youtube", "Upload to YouTube", "primary"))


def ad_check(*texts: str) -> str:
    """Words that can cost the video its ads, from every text a viewer sees or hears; quiet when there are none."""
    found = p.ad_flags(" ".join(texts))
    if not found:
        return '<p class="hint">Ad check: no words that limit ads.</p>'
    return (f'<p class="notice">Can limit ads: {esc(", ".join(found))}. Reword or cut them unless the story needs '
            'them, and keep every detail non-graphic.</p>')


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
            body += (f'{copy_label(f"title{n}", "Title")}'
                     f'<input id="title{n}" type="text" readonly value="{esc(c["hook"])}">{checks(c["hook"])}'
                     f'{copy_label(f"cap{n}", "Caption")}'
                     f'<textarea id="cap{n}" readonly rows="7">{esc(clips.caption(job, n))}</textarea>')
        label = "<button>Restore</button>" if dropped else '<button class="quiet">Drop</button>'
        toggle = (f'<form method="post" action="/job/{job.name}/drop"><input type="hidden" name="n" value="{n}">'
                  f'<div class="actions">{label}</div></form>') if review else ""
        score = f' <span class="score">{c["viral"]}% viral</span>' if c.get("viral") is not None else ""
        cards.append(f'<article class="panel shot{" dropped" if dropped else ""}">'
                     f'<h3>Clip {n} · {clips.mmss(c["start"])}–{clips.mmss(c["end"])}{score}</h3>{body}{toggle}</article>')
    return f'<div class="grid clips">{"".join(cards)}</div>'


def job_page(job: Path) -> str:
    """Title, then one progress card holding the next action (always in the first viewport), then the work."""
    status, note = p.get_status(job), runner.read_note(job)
    busy, lines = runner.is_busy(job), runner.read_log(job)
    index, state = stage(job)
    title, t = read(job / "topic.txt") or job.name, tone(job, state)
    line = esc(status_text(job))
    actions, work, retry = [], [], False
    if busy:
        since = int(time.time() - (job / "log.txt").stat().st_mtime) if lines else 0
        line = f"Working: {esc(current_step(job) or 'starting…')} ({since} s)"
        if runner.cancelled(job):
            line = f"Stopping: finishing the current step first… ({since} s)"
        else:
            actions.append(button(job, "cancel", "Cancel"))
        if status == "script_ok" and (job / "scenes.json").exists():  # the images so far; the page refreshes
            try:
                work.append(scene_grid(job, edit=False))
            except (OSError, ValueError, KeyError):  # scenes.json mid-write
                pass
    else:
        try:
            if runner.stalled(job):
                actions.append(button(job, "retry", "Retry", "go"))
                retry = True
            if is_episode(job):  # a long-form episode, either channel: made unattended; you check, fix and post it
                work += episode_panels(job, status)
                if status == "rendered":
                    actions[:0] = [button(job, "posted", "Mark posted", "go")]
                    upload_offer(job, actions, work)
            elif is_skit(job):  # Roommate Wars: runner makes it unattended from the topic; you watch, rework and post
                if (job / "skit.json").exists():
                    data = skit.load(job)
                    redo = status == "rendered" and not (job / "from_episode.json").exists()  # not an episode's lines
                    work += [skit_post_panel(job, data) if (job / "video.mp4").exists() else "",
                             skit_panels(job, data, rework=redo)]
                if status == "rendered":
                    actions[:0] = [button(job, "posted", "Mark posted", "go")]
                    upload_offer(job, actions, work)
            elif status == "drafted" and (job / "script.txt").exists():
                script = read(job / "script.txt")
                work.append(f'<form id="script" class="panel script" method="post" action="/job/{job.name}/approve_script">'
                            '<div class="script-head"><h2>Script</h2><p class="hint">Edit it freely. Approve sends it on '
                            'to scene planning.</p></div>'
                            f'<textarea name="script" rows="12" aria-label="Script">{esc(script)}</textarea>'
                            f'<div class="words"><p class="meta">{len(script.split())} words · aim for 60–75</p>'
                            f'{ad_check(script)}</div></form>')
                actions[:0] = ['<button class="primary" form="script">Approve script</button>',
                               f'<button form="script" formaction="/job/{job.name}/save_script">Save edits</button>']
            elif status == "script_ok" and next_step(job) == "await_images":
                data = p._scenes(job)
                work += [ad_check(data["title"], data.get("caption", ""), *(s["image_prompt"] for s in data["scenes"])),
                         scene_grid(job)]
                actions.insert(0, button(job, "approve_images", "Approve all images", "primary"))
            elif status == "rendered":  # the one review: every part has its own revise control
                data, stale = p._scenes(job), (job / STALE).exists()
                work += [post_panel(job, data), thumb_panel(job, data), viral_panel(job), script_panel(job),
                         style_panel(job, data),
                         '<div class="section-head"><h2>Scenes</h2><p class="hint">Redo any image, with a new prompt '
                         'if you like. The video updates when you press Re-render, once for all your changes.</p></div>',
                         scene_grid(job)]
                actions[:0] = [button(job, "posted", "Mark posted", "go")]
                upload_offer(job, actions, work)
                if stale:
                    line = "Your changes aren't in the video yet. Re-render it, then watch it again."
                    actions.insert(0, button(job, "rerender", "Re-render video", "primary"))
            elif status == "clips_ready":
                work += ['<div class="section-head"><h2>Clips</h2><p class="hint">Watch each one and drop the weak '
                         'ones. Pick again asks Gemini for new moments.</p></div>'
                         f'<p class="notice">{esc(CLIP_REMINDER)}</p>', downloads(job), clip_grid(job, review=True)]
                actions[:0] = [button(job, "posted", "Mark posted", "go"), button(job, "repick", "Pick again")]
            elif status == "done" and (job / "moments.json").exists():
                work += [downloads(job), clip_grid(job, review=False)]
            elif status in ("done", "rejected") and (job / "video.mp4").exists():
                work.append(f'<section class="panel solo">{video(job)}{downloads(job)}</section>')
        except Exception as e:  # e.g. a corrupt scenes.json: say why, and keep Reject reachable
            work = [f'<div class="alert">Can\'t show this step: {esc(repr(e))}</div>']
            actions, retry = [button(job, "retry", "Retry", "go")], True
        if (link := youtube_link(job)):
            actions.insert(0, f'<a class="btn" href="{esc(link)}" target="_blank" rel="noopener">Open on YouTube</a>')
        if runner.allowed("reject", status):
            actions.append(button(job, "reject", "Reject", "quiet"))
        if runner.allowed("delete", status):
            actions.append(delete_form(job))
    steps = "".join(f'<li class="done"><span>{s}</span></li>' if i < index else
                    f'<li class="now" aria-current="step"><span>{s}</span></li>' if i == index else
                    f"<li><span>{s}</span></li>" for i, s in enumerate(stages(job)))
    kind = kind_label(job)
    body = (f'<a class="back" href="/"><svg class="ico" aria-hidden="true"><use href="#i-back"/></svg>All jobs</a>'
            f'<header class="job-head"><h1>{esc(title)}</h1><p class="meta">{kind} · {esc(job.name)}'
            + (f" · Topic score {score}%" if (score := p.viral(job)) is not None else "") + '</p>'
            + f'{origin(job)}</header>'
            f'<section class="panel status-card" aria-label="Progress">'
            f'<ol class="steps {t}" aria-label="{step_text(job, index)}">{steps}</ol>'
            f'<p class="status {t}">{doing(job) if t != "off" else ""}{line}</p>{bar(job) if t != "off" else ""}'
            + ('<p class="hint">Retry runs this step again and keeps the finished work. If it fails the same way twice, '
               'Reject the job and start the topic again.</p>' if retry else "")
            + (f'<div class="actions">{"".join(actions)}</div>' if actions else "") + "</section>")
    if note and busy:  # otherwise the status line already says it
        body += f'<div class="alert">{esc(note)}</div>'
    body += "".join(work)  # while busy only the images drawn so far, if any
    if lines:
        shown = [esc(l) for l in lines]
        shown[-1] = f'<span class="last">{shown[-1]}</span>'
        body += f'<section class="panel"><h2>Activity</h2><pre class="log">{chr(10).join(shown)}</pre></section>'
    return page(f'<div class="job">{body}</div>', refresh=5 if busy else 0, title=title)


def origin(job: Path) -> str:
    """'From <season> Ep. N' under a Short cut from an episode, linked to the episode's page while it exists."""
    if not (mark := from_episode(job)):
        return ""
    ep = find_job(str(mark.get("episode_job", "")))
    return (f'<p class="meta">From <a href="/job/{ep.name}">{esc(read(ep / "topic.txt"))}</a></p>' if ep else
            f'<p class="meta">From Ep. {esc(mark.get("n", ""))}</p>')


EPISODE_ACTIONS = {"reject", "posted", "youtube", "rework", "delete"}  # what an episode's page offers (rework: Fix all)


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
    if is_episode(job) and action not in EPISODE_ACTIONS:  # a Short's script, scene or post action would break it
        return
    made = p.get_status(job) == "rendered"  # changes to a finished video wait for one Re-render
    if action in ("approve_script", "save_script", "revise_script"):
        script = form.get("script", "").strip()
        if not script:  # a blanked textarea must not wipe the script
            return
        (job / "script.txt").write_text(script, encoding="utf-8")
    if action == "revise_script":  # Remake: everything after the script is made again from it
        runner.unmake(job)
    if action == "regen":
        n = form.get("n", "")
        if n.isdecimal() and 1 <= int(n) <= len(p._scenes(job)["scenes"]):
            if made:
                (job / STALE).touch()
            runner.start(runner.regen_scene, job, int(n), form.get("prompt", "").strip() or None)
    if action == "rerender":
        (job / STALE).unlink(missing_ok=True)
    if action == "restyle":  # every scene drawn again in the (new) palette, then rendered again; the voice stays
        data = p._scenes(job)
        data["palette"] = " ".join(form.get("palette", "").split())[:80]
        runner._save_scenes(job, data)
        runner.start(runner.restyle_images, job)  # deletes nothing first: the video stays postable until it's done
    if action == "thumbnail":  # about a second of ffmpeg, so it runs right here
        n = form.get("scene", "")
        if n.isdecimal() and 1 <= int(n) <= len(p._scenes(job)["scenes"]):
            try:
                p.make_thumbnail(job, int(n), " ".join(form.get("text", "").split())[:60] or None)
            except Exception as e:  # e.g. the scene's image is gone: say so in the activity log
                runner.log(job, f"Thumbnail failed: {e}")
    if action == "save_post":  # the title and description are outside the video: saved as typed, no render
        title = re.sub(r"(\s*#\w+)+$", "", " ".join(form.get("title", "").split()))[:100]  # hashtags are added back
        if not title:
            return
        data = p._scenes(job)
        data["title"] = title
        if description := form.get("description", "").strip():  # pasted exactly as typed; its hashtags are the tags
            data["description"] = description[:5000]  # YouTube's limit
            data["hashtags"] = re.findall(r"#(\w+)", description)[:15] or data["hashtags"]
        runner._save_scenes(job, data)
    if action == "describe":
        runner.start(runner.describe_post, job)  # Gemini takes seconds: the page shows it working
    if action == "rework" and not is_skit(job):  # a skit has its own Rework script; an episode its own Fix all
        runner.start(runner.rework_episode if is_episode(job) else runner.rework, job)
    # A skit's Rework script: Gemini rewrites it, then the voices and the Short are made again. Never for a Short cut
    # from an episode: its lines are the episode's.
    if action == "rework_skit" and is_skit(job) and not (job / "from_episode.json").exists():
        runner.start(runner.rework_skit, job)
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
        if is_episode(job):  # out of its season's story: Make next episode makes this number again
            runner.reject_shorts(job)  # and its Shorts not posted yet, which point to it
            try:
                series.unrecord(series.season_of(job)[0], job)
            except (OSError, ValueError, KeyError):  # its season is gone: there's no story to leave
                pass
    if action in ("approve_script", "approve_images", "repick", "rerender", "revise_script"):
        runner.start(runner.advance, job)
    if action == "youtube" and token_path(channels.job_channel(job)).exists() and not p.uploaded(job):
        runner.start(runner.upload_youtube, job)  # minutes for a big file: progress shows on the page
    if action in ("save_post", "thumbnail", "drop"):  # the phone copy follows every edit to what gets posted
        runner._phone_copy(job, pin=False)


# The Office (/office): the pipeline's work as six pixel-art workers at their desks. Read-only, from what runner already
# tracks (BUSY, each job's last log line, SUGGESTING); it changes nothing. All motion is CSS keyframes, no script.
OFFICE_CSS = """
/* Pixel-art workers on a tiled floor. The art is SVG rects with crisp edges, 4 px a pixel (3 on a phone); the words
   keep the dashboard's own type and colours. Motion steps like sprite frames, and --t (from the server's clock) keeps
   every loop in step across the 4 s refreshes. */
.office { --ch: #8693a8; --pxc: polygon(2px 0, calc(100% - 2px) 0, calc(100% - 2px) 2px, 100% 2px,
  100% calc(100% - 2px), calc(100% - 2px) calc(100% - 2px), calc(100% - 2px) 100%, 2px 100%, 2px calc(100% - 2px),
  0 calc(100% - 2px), 0 2px, 2px 2px);
  display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: 24px; align-items: start; margin-top: 18px; }
.ch-lantern { --ch: #f5a524; } .ch-skits { --ch: #2dd4bf; }
.floor { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); grid-auto-flow: row dense; align-items: end;
  gap: 36px 16px; padding: 28px 16px 22px; border: 1px solid var(--line); border-radius: 8px;
  background: repeating-conic-gradient(#0f1729 0 25%, #111a2e 0 50%) 0 0 / 32px 32px; }
.desk { --shade: color-mix(in srgb, var(--shirt) 68%, #000); display: grid; grid-template-columns: minmax(0, 1fr);
  justify-items: center; align-content: end; gap: 6px; min-width: 0; text-align: center; }
.plate { display: flex; flex-wrap: wrap; justify-content: center; align-items: baseline; gap: 0 8px; }
.plate h2 { font-size: 15px; } .plate span, .desk .st { font-size: 13px; color: var(--faint); }
.desk.busy .st { color: var(--cyan); }
.art { display: block; padding: 4px; border-radius: 6px; transition: background-color .15s; }
.art:hover, .desk.open .art { background: rgba(163, 177, 198, .1); }
.px { display: block; width: 192px; height: 144px; image-rendering: pixelated; }
.px * { transform-box: fill-box; }
.px .a { fill: #3a4a68; } .px .b { fill: #26324d; } .px .c { fill: #1a2440; } .px .e { fill: #060a14; }
.px .f { fill: #5b6f8f; } .px .m { fill: #a3b1c6; } .px .w { fill: #e8eef5; } .px .o { fill: #3f6fb0; }
.px .n { fill: #5a9a5a; } .px .g { fill: var(--ch); } .px .q { fill: color-mix(in srgb, var(--ch) 16%, #060a14); }
.px .h { fill: var(--hair); } .px .s { fill: var(--skin); } .px .t { fill: var(--shirt); } .px .u { fill: var(--shade); }
.px .k { fill: var(--acc); }
.px .tap { animation: tap .5s steps(1) var(--t) infinite; }
.px .tap2 { animation: tap .5s steps(1) calc(var(--t) - .25s) infinite; }
.px .talk { animation: tap .4s steps(1) var(--t) infinite; }
.px .paint { animation: paint 2s steps(1) var(--t) infinite; }
.px .sip { animation: sip 6s steps(1) var(--t) infinite; }
.px .nod { animation: nod 4s steps(1) var(--t) infinite; }
.px .zz { animation: zz 3s steps(6) var(--t) infinite; }
.px .blink { animation: blink 1s steps(1) var(--t) infinite; }
.px .wipe { animation: wipe 4s steps(5) var(--t) infinite; }
.px .wiper { animation: wiper 4s steps(6) var(--t) infinite; }
.px .wave path { transform-origin: 50% 50%; animation: wave .6s steps(3) var(--t) infinite; }
.px .wave path:nth-child(2n) { animation-delay: calc(var(--t) - .2s); }
.px .wave path:nth-child(3n) { animation-delay: calc(var(--t) - .4s); }
.px .roll { animation: roll 3s steps(9) var(--t) infinite; }
.px .lift { animation: lift 1.2s steps(4) var(--t) infinite; }
.px .fill { transform-origin: 0 0; animation: fill 4s steps(7) var(--t) infinite; }
.px .scan { animation: scan 4s steps(1) var(--t) infinite; }
@keyframes tap { 50% { transform: translateY(-1px); } }
@keyframes paint { 25%, 75% { transform: translateX(-1px); } 50% { transform: translate(-2px, 1px); } }
@keyframes sip { 60% { transform: none; } 70%, 90% { transform: translate(-2px, -4px); } }
@keyframes nod { 50%, 100% { transform: translateY(1px); } }
@keyframes zz { from { transform: translateY(2px); opacity: 0; } 20% { opacity: 1; }
  to { transform: translate(2px, -4px); opacity: 0; } }
@keyframes blink { 50% { opacity: 0; } }
@keyframes wipe { from { transform: translateY(-10px); } }
@keyframes wiper { from { transform: translateX(-18px); } }
@keyframes wave { 50% { transform: scaleY(.25); } }
@keyframes roll { to { transform: translateX(-18px); } }
@keyframes lift { from { transform: translateY(2px); } to { transform: translateY(-2px); } }
@keyframes fill { from { transform: scaleX(0); } }
@keyframes scan { 25% { transform: translate(8px, 1px); } 50% { transform: translate(5px, 3px); }
  75% { transform: translate(1px, 2px); } }
/* Speech bubbles, tickets and the popup: pixel corners (--pxc) and a stepped tail drawn in box-shadow pixels. */
.say, .pop { position: relative; width: 100%; padding-bottom: 8px; text-align: left; --f: var(--raised); }
.say { max-width: 290px; --b: color-mix(in srgb, var(--ch) 55%, var(--line-strong)); }
.say:hover { --f: var(--hover); }
.say::after, .pop::after { content: ""; position: absolute; top: calc(100% - 10px); width: 2px; height: 2px; }
.say::after { left: calc(50% - 5px); background: var(--b); box-shadow: 2px 0 var(--f), 4px 0 var(--f),
  6px 0 var(--f), 8px 0 var(--b), 0 2px var(--b), 2px 2px var(--f), 4px 2px var(--f), 6px 2px var(--b), 0 4px var(--b),
  2px 4px var(--f), 4px 4px var(--b), 0 6px var(--b), 2px 6px var(--b), 0 8px var(--b); }
.bub, .tix a, .boxes a, .pop-in { clip-path: var(--pxc); }
.bub { display: grid; gap: 4px; min-height: 44px; padding: 10px 12px 12px; background: var(--f);
  border: 2px solid var(--b); color: var(--text); text-decoration: none; }
.bub b { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden;
  font-size: 15px; font-weight: 600; line-height: 1.25; overflow-wrap: anywhere; }
.office a:hover { color: var(--text); }
.office :is(.bub, .tix a, .boxes a):focus-visible { outline: 0; box-shadow: inset 0 0 0 2px var(--amber); }
.who { display: flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 600; color: var(--muted); }
.pip { flex: none; width: 8px; height: 8px; background: var(--ch); }
.now { font-size: 13px; color: var(--muted); overflow-wrap: anywhere; }
.tix { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: minmax(0, 1fr); gap: 4px;
  width: 100%; max-width: 270px; }
.tix a { display: flex; align-items: center; gap: 8px; min-height: 36px; padding: 4px 10px; background: var(--surface);
  border: 2px solid color-mix(in srgb, var(--ch) 40%, var(--line)); font-size: 13px; text-decoration: none; }
.tix span { flex: 1; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; font-weight: 600; }
.tix em, .pop .log { font: 500 12px/1.6 var(--mono); font-style: normal; color: var(--faint); }
.pop { width: min(360px, 100%); }
.pop:focus { outline: 0; }
.pop::after { left: calc(50% - 7px); background: var(--line-strong); box-shadow: 2px 0 var(--f), 4px 0 var(--f),
  6px 0 var(--f), 8px 0 var(--f), 10px 0 var(--f), 12px 0 var(--line-strong), 2px 2px var(--line-strong),
  4px 2px var(--f), 6px 2px var(--f), 8px 2px var(--f), 10px 2px var(--line-strong), 4px 4px var(--line-strong),
  6px 4px var(--f), 8px 4px var(--line-strong), 6px 6px var(--line-strong); }
.pop-in { background: var(--f); border: 2px solid var(--line-strong); }
.pop-bar { display: flex; align-items: center; gap: 8px; padding-left: 14px; background: var(--rail);
  border-bottom: 2px solid var(--line-strong); }
.pop-bar h3 { flex: 1; min-width: 0; font-size: 15px; } .pop-bar h3 span { font-size: 13px; font-weight: 400; color: var(--faint); }
.pop-x { display: grid; place-items: center; flex: none; width: 44px; height: 44px; color: var(--muted); }
.pop-x:hover { color: var(--text); background: var(--hover); }
.pop ul { list-style: none; margin: 0; padding: 0; }
.pop li, .pop .does { display: grid; gap: 5px; padding: 12px 14px; }
.pop li + li { border-top: 1px solid var(--line); }
.pop li > a { justify-self: start; font-weight: 600; overflow-wrap: anywhere; text-decoration-color: var(--line-strong); }
.pop .log { margin: 4px 0 0; padding: 8px 10px; border-radius: 4px; background: var(--rail); white-space: pre-wrap;
  overflow-wrap: anywhere; }
.pop .log b { color: var(--text); font-weight: 500; }
.pop .does { color: var(--muted); font-size: 14px; }
/* The waiting shelf: each job a box on a plank. */
.shelf h2 { display: flex; align-items: center; gap: 8px; }
.boxes { list-style: none; margin: 14px 0 0; padding: 0; display: grid; gap: 14px; }
.boxes li { position: relative; padding-bottom: 6px; border-bottom: 4px solid var(--line-strong); }
.boxes li::before, .boxes li::after { content: ""; position: absolute; bottom: -10px; left: 12px; width: 4px; height: 6px;
  background: var(--line-strong); }
.boxes li::after { left: auto; right: 12px; }
.boxes a { display: grid; gap: 2px; min-height: 44px; padding: 8px 10px; background: var(--raised);
  border: 2px solid color-mix(in srgb, var(--ch) 45%, var(--line)); text-decoration: none; }
.boxes b { display: flex; align-items: center; gap: 8px; font-size: 14px; font-weight: 600; overflow-wrap: anywhere; }
.boxes span { font-size: 13px; color: var(--muted); }
@media (max-width: 1180px) { .office { grid-template-columns: minmax(0, 1fr); } }
@media (max-width: 900px) { .floor { grid-template-columns: repeat(2, minmax(0, 1fr)); } .desk.open { grid-column: 1 / -1; } }
@media (max-width: 560px) {
  .floor { gap: 28px 8px; padding: 18px 8px 14px; background-size: 24px 24px; }
  .px { width: 144px; height: 108px; } .art { padding: 2px; }  /* two desks side by side down to 360 px */
  .plate { flex-direction: column; align-items: center; }  /* every plate the same height: desks stay in line */
  .bub { padding: 8px 9px 10px; } .bub b { font-size: 14px; }
}
@media (pointer: coarse) { .tix a { min-height: 44px; } }
@media (prefers-reduced-motion: reduce) { .office * { animation: none !important; } }
/* A refresh shows the same office: no page fade, each desk cross-fades on its own (view-transition-name). */
@media (prefers-reduced-motion: no-preference) {
  ::view-transition-old(root), ::view-transition-new(root) { animation: none; }
}
"""
# key: name, role, what it does (its popup while idle), idle habit
WORKERS = {
    "scout": ("Scout", "Topics and trends", "Finds what to make next: asks Gemini for fresh topics, reads rival "
              "channels' rising Shorts, and rewrites each channel's niche every Monday.", "coffee"),
    "writer": ("Writer", "Scripts and skits", "Writes each story's script or skit with Gemini, then splits a script "
               "into its scenes.", "doze"),
    "artist": ("Artist", "Scene images", "Draws every scene picture and a skit's backgrounds, for free: Cloudflare's "
               "free tier and this PC's graphics card, as Settings says.", "coffee"),
    "voice": ("Voice", "Narration and voices", "Reads the narration in your cloned voice, gives a skit's cast their "
              "voices, and transcribes clip videos.", "doze"),
    "editor": ("Editor", "The video", "Cuts it all together: zoom clips, music, whooshes, captions and motion "
               "graphics, then levels the sound.", "coffee"),
    "publisher": ("Publisher", "YouTube uploads", "Uploads a finished video to YouTube when you press Upload to "
                  "YouTube. Never by itself.", "doze"),
}
HABITS = {"coffee": "coffee break", "doze": "dozing"}
DOING = {"writer": ("Writing", "writing"), "artist": ("Drawing images", "drawing images for"),
         "voice": ("Recording voices", "voicing"), "editor": ("Editing the video", "editing"),
         "publisher": ("Uploading", "uploading")}  # (name plate, sentence)
# The desk a running job sits at: the first worker with one of its words in the job's last log line (runner, pipeline,
# skit_video, uploader and clips write them), else its step (STAGE_DESK). Order matters: "Drawing the frames…" is a
# skit's render (Editor), not its backgrounds (Artist); "Narration ready" ends the voice, inside the render.
DESK_WORDS = (
    ("publisher", ("uploading to youtube", "on youtube", "thumbnail not set")),
    ("editor", ("drawing the frames", "leveling the sound", "zoom clip", "joining", "whoosh", "motion graphics",
                "captions", "timing the words", "narration ready", "cutting clip")),
    ("voice", ("voice", "narrat", "transcrib", "chatterbox")),
    ("artist", ("draw", "image", "scene ")),
    ("writer", ("writing", "splitting", "rework", "fixing the viral", "moments", "script", "skit", "description")),
)
STAGE_DESK = ("writer", "writer", "artist", "editor", "publisher", "publisher")
CLIP_DESK = ("voice", "voice", "writer", "editor", "publisher", "publisher")
LOOKS = {"scout": ("#c68642", "#3b2a20", "#6b7f45", "#4f6a32"), "writer": ("#f1c27d", "#231c2e", "#4f6d9a", "#4f6d9a"),
         "artist": ("#8d5524", "#16121a", "#8a5a8f", "#c25b72"), "voice": ("#e0ac69", "#7a4322", "#a3573f", "#a3573f"),
         "editor": ("#ffdbac", "#9aa3ad", "#4f5aa3", "#4f5aa3"),
         "publisher": ("#6b4423", "#2b1a10", "#3f7a5c", "#d9c27a")}  # skin, hair, shirt, hat


def _runs(x0: int, y0: int, rows: str) -> list[tuple]:
    """Pixel rows ('/' between rows, a letter per pixel, '.' clear) as (x, y, w, h, colour) runs."""
    return [(x0 + m.start(), y0 + dy, len(m[0]), 1, m[1]) for dy, row in enumerate(rows.split("/"))
            for m in re.finditer(r"([^.])\1*", row)]


def _g(rects: list, cls: str = "", split: bool = False) -> str:
    """One <path> per colour, or per rect with split (to animate each); a letter is a CSS class, '#…' a fill."""
    paths: dict = {}
    for i, (x, y, w, h, c) in enumerate(rects):
        paths.setdefault(i if split else c, [c, ""])[1] += f"M{x} {y}h{w}v{h}h-{w}z"
    body = "".join(f'<path {"fill" if c[0] == "#" else "class"}="{c}" d="{d}"/>' for c, d in paths.values())
    return f'<g class="{cls}">{body}</g>' if cls else body


# A 48x36 scene from behind the worker: the desk and monitor, the worker in its chair, the props either side.
DESK_PX = [(2, 17, 44, 3, "a"), (2, 20, 44, 3, "b"), (3, 23, 2, 12, "b"), (43, 23, 2, 12, "b"), (14, 2, 20, 13, "c"),
           (15, 3, 18, 11, "e"), (22, 15, 4, 2, "c"), (19, 17, 10, 1, "c"), (15, 18, 18, 1, "f")]
CHAIR_PX = [(19, 29, 10, 1, "c"), (18, 30, 12, 4, "c"), (19, 30, 10, 1, "b"), (23, 34, 2, 1, "c"), (19, 35, 10, 1, "c")]
TORSO_PX = [(22, 22, 4, 1, "s")] + _runs(16, 23, "..ttttuuuutttt../.tttttttttttttt./" + "/".join(["tttttttuuttttttt"] * 6))
HEAD_PX = _runs(19, 14, "...hhhh.../..hhhhhh../.hhhhhhhh./.hhhhhhhh./shhhhhhhhs/shhhhhhhhs/.hhhhhhhh./..hhhhhh../"
                        "...ssss...")
HAND_L, HAND_R = [(15, 20, 2, 5, "t"), (15, 18, 2, 2, "s")], [(31, 20, 2, 5, "t"), (31, 18, 2, 2, "s")]
MUG_PX = [(31, 20, 2, 3, "t"), (31, 18, 2, 2, "s"), (33, 17, 3, 3, "m"), (33, 17, 3, 1, "w"), (36, 18, 1, 1, "m")]
STEAM_PX, SLIPS_PX = [(34, 14, 1, 2, "m"), (35, 12, 1, 1, "m")], [(4, 18, 6, 1, "w"), (5, 19, 6, 1, "m")]
ZZ_PX = _runs(29, 9, "mmm/.m./mmm") + _runs(32, 3, "mmmm/..m./.m../mmmm")
HATS = {"scout": [(21, 13, 6, 1, "k"), (20, 14, 8, 2, "k"), (23, 15, 2, 1, "h")],
        "writer": [(20, 21, 8, 3, "h"), (21, 24, 6, 1, "h")],
        "artist": [(20, 13, 9, 2, "k"), (22, 12, 5, 1, "k"), (24, 11, 1, 1, "k")],
        "voice": [(20, 13, 8, 1, "c"), (19, 14, 1, 3, "c"), (28, 14, 1, 3, "c"), (18, 17, 2, 3, "c"), (28, 17, 2, 3, "c"),
                  (18, 18, 1, 1, "f"), (29, 18, 1, 1, "f")],
        "editor": [(22, 15, 4, 2, "s"), (23, 14, 2, 1, "s")],
        "publisher": [(22, 12, 4, 2, "h"), (23, 11, 2, 1, "h"), (22, 13, 4, 1, "k")]}
PROPS = {  # a globe and binoculars; papers and pencils; a palette and brushes; a mic; a film reel and a clapper; a plant
    "scout": _runs(5, 9, ".oooo./onnooo/onnnoo/oonooo/ooooon/.oooo.") + [
        (7, 15, 2, 1, "f"), (6, 16, 4, 1, "f"), (36, 14, 3, 3, "c"), (40, 14, 3, 3, "c"), (39, 15, 1, 1, "c"),
        (37, 15, 1, 1, "f"), (41, 15, 1, 1, "f")],
    "writer": [(4, 13, 8, 1, "w"), (4, 14, 8, 1, "m"), (5, 15, 8, 1, "w"), (4, 16, 8, 1, "m"), (37, 13, 4, 4, "f"),
               (38, 9, 1, 4, "#e0b84a"), (39, 10, 1, 3, "#c96f5a")],
    "artist": [(4, 15, 8, 2, "#a87a4a"), (5, 15, 1, 1, "#e06a5a"), (7, 15, 1, 1, "#5a9ae0"), (9, 16, 1, 1, "#e0c45a"),
               (10, 15, 1, 1, "#7ac67a"), (37, 13, 4, 4, "m"), (38, 9, 1, 4, "#a87a4a"), (40, 10, 1, 3, "#a87a4a"),
               (38, 8, 1, 1, "#e06a5a"), (40, 9, 1, 1, "#5a9ae0")],
    "voice": [(10, 16, 6, 1, "c"), (12, 10, 1, 6, "f"), (11, 6, 3, 4, "c"), (11, 6, 3, 1, "f"), (37, 14, 3, 3, "m"),
              (40, 15, 1, 1, "m")],
    "editor": _runs(4, 10, ".cccc./cfccfc/ccffcc/cfccfc/.cccc.") + [
        (6, 15, 2, 2, "c"), (36, 13, 7, 4, "c"), (36, 12, 7, 1, "w"), (37, 12, 1, 1, "c"), (39, 12, 1, 1, "c"),
        (41, 12, 1, 1, "c")],
    "publisher": [(6, 14, 4, 3, "#8a5a3a"), (5, 10, 2, 3, "#4f8a4f"), (7, 8, 2, 6, "#4f8a4f"), (9, 11, 2, 3, "#4f8a4f"),
                  (35, 15, 9, 2, "f"), (35, 13, 1, 2, "f"), (43, 13, 1, 2, "f"), (36, 13, 7, 1, "m"),
                  (36, 14, 7, 1, "w")]}
EDIT_PX = [(16, 5, 5, 2, "g"), (22, 5, 7, 2, "f"), (30, 5, 3, 2, "g"), (15, 8, 8, 2, "m"), (24, 8, 4, 2, "g"),
           (29, 8, 3, 2, "m")]  # one 18-pixel stretch of timeline; two side by side roll as one
SCREENS = {  # what each busy worker's monitor shows, in the job's channel colour (g) on its tint (q)
    "scout": _g([(x, y, 1, 1, "f") for x in (17, 21, 25, 29) for y in (5, 8, 11)]) + _g([(26, 6, 1, 2, "w")], "blink")
             + _g([(17, 5, 3, 1, "g"), (16, 6, 1, 3, "g"), (20, 6, 1, 3, "g"), (17, 9, 3, 1, "g"), (20, 9, 1, 1, "g"),
                   (21, 10, 1, 1, "g"), (22, 11, 1, 1, "g")], "scan"),
    "writer": _g([(17, 5, 13, 1, "g"), (17, 7, 10, 1, "g"), (17, 9, 14, 1, "g"), (17, 11, 8, 1, "g")])
              + _g([(26, 11, 1, 1, "w")], "blink") + _g([(15, 14, 18, 10, "q")], "wipe"),
    "artist": _g([(28, 4, 3, 3, "w"), (18, 5, 1, 1, "w"), (22, 4, 1, 1, "w"), (24, 7, 1, 1, "w"), (17, 8, 6, 2, "g"),
                  (26, 9, 5, 1, "g"), (15, 10, 18, 2, "g"), (15, 12, 18, 2, "b")]) + _g([(33, 3, 18, 11, "q")], "wiper"),
    "voice": _g([(x, 5, 1, 7, "g") for x in range(17, 32, 2)], "wave", split=True),
    "editor": _g(EDIT_PX + [(x + 18, y, w, h, c) for x, y, w, h, c in EDIT_PX], "roll")
              + _g([(15, 11, 18, 1, "f"), (24, 4, 1, 9, "w")]),
    "publisher": _g([(23, 4, 1, 1, "g"), (22, 5, 3, 1, "g"), (21, 6, 5, 1, "g"), (23, 7, 1, 3, "g")], "lift")
                 + _g([(17, 11, 14, 1, "c")]) + _g([(17, 11, 14, 1, "g")], "fill")}


def desk_art(key: str, busy: bool, stack: bool) -> str:
    """The worker at its desk: busy, it types, paints or talks while its screen works; idle, it sips coffee or dozes."""
    coffee = not busy and WORKERS[key][3] == "coffee"
    screen = f'<g clip-path="url(#s-{key})">{_g([(15, 3, 18, 11, "q")])}{SCREENS[key]}</g>' if busy else ""
    move = "talk" if busy and key == "voice" else "nod" if not busy and not coffee else ""
    head = f'<g class="{move}">{_g(HEAD_PX)}{_g(HATS[key])}</g>'  # the hat after the head: long hair hides the neck
    if busy and key == "artist":
        arms = _g(HAND_L) + _g(HAND_R[:1]) + _g(HAND_R[1:] + [(33, 15, 1, 3, "w")], "paint")  # a brush in hand
    elif busy and key != "voice":
        arms = _g(HAND_L, "tap") + _g(HAND_R, "tap2")
    elif coffee:
        arms = _g(HAND_L) + f'<g class="sip">{_g(MUG_PX)}{_g(STEAM_PX, "blink")}</g>'
    else:
        arms = _g(HAND_L) + _g(HAND_R)
    extra = (_g([(9, 6, 1, 1, "g"), (8, 7, 1, 2, "g"), (9, 9, 1, 1, "g")], "blink") if busy and key == "voice" else
             _g(ZZ_PX, "zz") if not busy and not coffee else "")
    return (f'<svg class="px" viewBox="0 0 48 36" shape-rendering="crispEdges" aria-hidden="true" focusable="false">'
            f'<clipPath id="s-{key}"><path d="M15 3h18v11H15z"/></clipPath>{_g(DESK_PX)}{screen}'
            f'{_g(PROPS[key] + (SLIPS_PX if stack else []))}{_g(TORSO_PX + ([(31, 19, 2, 6, "t")] if coffee else []))}'
            f'{head}{arms}{_g(CHAIR_PX)}{extra}</svg>')


def desk_for(job: Path, index: int, last: str) -> str:
    low = last.lower()
    return next((worker for worker, words in DESK_WORDS if any(w in low for w in words)),
                (CLIP_DESK if clips.is_clip(job) else STAGE_DESK)[min(max(index, 0), 5)])


def office_jobs() -> tuple[dict[str, list], list]:
    """Each worker's running jobs as (job, stage, state, step, log tail), and the waiting shelf: running jobs waiting
    their turn on the graphics card, then unfinished ones not running (queued for the next run, or stopped). Finished
    jobs and videos waiting for you are the home board's."""
    desks: dict[str, list] = {key: [] for key in WORKERS}
    shelf = []
    for job in runner.jobs():
        busy = runner.is_busy(job)
        if not busy and p.get_status(job) in ("rendered", "clips_ready", "done", "rejected"):
            continue
        lines = runner.read_log(job, 4)
        last = lines[-1].split("  ", 1)[-1] if lines else ""
        item = (job, *stage(job), last, lines)
        if busy and not last.startswith("Waiting"):
            desks[desk_for(job, item[1], last)].append(item)
        else:
            shelf.append((busy, item))
    return desks, [item for _, item in sorted(shelf, key=lambda s: not s[0])]


def scout_work() -> list[str]:
    """What the Scout is doing: Gemini suggesting topics or finding the best one, or a look at rival channels."""
    work = []
    if runner.SUGGESTING.is_set():
        theme = (runner.FINDING or [""])[0]
        work.append(f"Finding the best “{theme}” topic with Gemini…" if theme else "Asking Gemini for fresh topics…")
    work += [f"Reading rival channels' rising Shorts for {channels.get(key).name}…"
             for key in sorted(getattr(analytics, "_rivals_busy", set()).copy())]  # a copy: threads change it
    return work


def job_title(job: Path) -> str:
    return esc(read(job / "topic.txt").strip() or job.name)


def step_count(job: Path, index: int, last: str) -> str:
    """'3/6' or '45%' from the step's own words, else the step's name: a ticket's short note."""
    m = re.search(r"\d+/\d+|\d+%", last)
    return m[0] if m else stages(job)[min(max(index, 0), 5)]


def bubble(job: Path, index: int, state: str, last: str, lines: list) -> str:
    ch = channels.job_channel(job)
    return (f'<div class="say ch-{ch.key}"><a class="bub" href="/job/{job.name}"><span class="who"><i class="pip">'
            f'</i>{esc(ch.name)}</span><b>{job_title(job)}</b><span class="now">{esc(last or "Starting…")}</span>'
            f'{track(job, index, state)}</a></div>')


def office_popup(key: str, jobs: list, scout: list[str]) -> str:
    """The worker's window, opened by ?open=<worker>: each job at its desk with its step, track and last log lines,
    or what the Scout is looking at, or what the worker does and that it is idle. The page refresh keeps it live."""
    name, role, does, habit = WORKERS[key]
    items = ""
    for job, index, state, last, lines in jobs:
        ch, log = channels.job_channel(job), [esc(line) for line in lines]
        if log:
            log[-1] = f"<b>{log[-1]}</b>"
        items += (f'<li class="ch-{ch.key}"><a href="/job/{job.name}">{job_title(job)}</a><span class="who">'
                  f'<i class="pip"></i>{esc(ch.name)} · {kind_label(job)}</span><p class="now">{esc(last or "Starting…")}'
                  f'</p>{track(job, index, state)}' + (f'<pre class="log">{chr(10).join(log)}</pre>' if log else "")
                  + "</li>")
    if key == "scout" and scout:
        items = "".join(f'<li><p class="now">{esc(s)}</p></li>' for s in scout)
    if key == "scout":  # the weekly niche runs inside the daily run, unflagged: when it last ran is what is known
        for k, d in runner.niche_updated().items():
            if k in channels.CHANNELS and re.fullmatch(r"\d{4}-\d\d-\d\d", str(d)):
                when = date.fromisoformat(d).strftime("%b %d").replace(" 0", " ")
                items += f'<li><p class="now">{esc(channels.get(k).name)}’s niche last rewritten {when}</p></li>'
    body = (f'<ul>{items}</ul>' if (scout if key == "scout" else jobs) else
            f'<p class="does">{esc(does)}</p>' + (f"<ul>{items}</ul>" if items else "")
            + f'<p class="does st">Idle · {HABITS[habit]}</p>')
    return (f'<section class="pop" id="pop-{key}" aria-labelledby="pop-{key}-h" tabindex="-1"><div class="pop-in">'
            f'<div class="pop-bar"><h3 id="pop-{key}-h">{name} <span>{role}</span></h3>'
            f'<a class="pop-x" href="/office#w-{key}" aria-label="Close {name}\'s window"><svg class="ico" viewBox="0 0 24 24" '
            f'aria-hidden="true"><path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/></svg></a></div>{body}</div></section>')


def station(key: str, jobs: list, scout: list[str], opened: bool) -> str:
    """One desk: the speech bubble (the first job), more jobs at this step stacked as tickets, the worker, its name
    and state in words; or, opened, the worker's window above it."""
    name, role, does, habit = WORKERS[key]
    work = scout if key == "scout" else jobs
    plate, sentence = f"Idle · {HABITS[habit]}", f"idle, {HABITS[habit]}"
    if key == "scout" and scout:
        bubbles = (f'<div class="say"><a class="bub" href="/#topics"><span class="who"><i class="pip"></i>Up next</span>'
                   f'<b>{esc(scout[0])}</b></a></div>')
        tickets = "".join(f'<li><a href="/#topics"><span>{esc(s)}</span></a></li>' for s in scout[1:])
        plate, sentence = "Looking for topics", scout[0].rstrip("…")
    elif jobs:
        bubbles = bubble(*jobs[0])
        tickets = "".join(f'<li class="ch-{channels.job_channel(j).key}"><a href="/job/{j.name}"><i class="pip"></i>'
                          f'<span>{job_title(j)}</span><em>{esc(step_count(j, i, last))}</em></a></li>'
                          for j, i, _, last, _ in jobs[1:])
        job, index, _, last, _ = jobs[0]
        plate = DOING[key][0] + (f" · {len(jobs)} jobs" if len(jobs) > 1 else "")
        sentence = (f"{DOING[key][1]} “{read(job / 'topic.txt').strip() or job.name}” ({step_count(job, index, last)})"
                    + (f", and {len(jobs) - 1} more" if len(jobs) > 1 else ""))
    else:
        bubbles = tickets = ""
    label = f"Close {name}'s window" if opened else f"{name}, {sentence}. Show what {name} is doing"
    top = office_popup(key, jobs, scout) if opened else (f'<ul class="tix">{tickets}</ul>' if tickets else "") + bubbles
    ch = f" ch-{channels.job_channel(jobs[0][0]).key}" if key != "scout" and jobs else ""
    skin, hair, shirt, acc = LOOKS[key]
    return (f'<section class="desk {"busy" if work else "idle"}{" open" if opened else ""}" id="w-{key}" '
            f'aria-labelledby="w-{key}-h" style="--skin:{skin};--hair:{hair};--shirt:{shirt};--acc:{acc};'
            f'view-transition-name:desk-{key}">{top}'
            f'<a class="art{ch}" href="{"/office#w-" + key if opened else f"/office?open={key}#pop-{key}"}" '
            f'aria-label="{esc(label)}">{desk_art(key, bool(work), len(work) > 1)}</a>'
            f'<div class="plate"><h2 id="w-{key}-h">{name}</h2><span>{role}</span></div>'
            f'<p class="st">{esc(plate)}</p></section>')


def shelf_panel(shelf: list) -> str:
    rows = []
    for job, index, state, last, lines in shelf:
        waiting = runner.is_busy(job)
        why, t = ("Waiting for its turn on the graphics card", "") if waiting else (status_text(job), tone(job, state))
        rows.append(f'<li class="ch-{channels.job_channel(job).key}"><a href="/job/{job.name}"><b><i class="pip"></i>'
                    f'{job_title(job)}</b><span class="{t}">{esc(why)}</span></a></li>')
    body = (f'<ul class="boxes">{"".join(rows)}</ul>' if rows else
            '<p class="empty">Nothing waiting. A job waiting its turn on the graphics card sits here.</p>')
    return (f'<aside class="panel shelf" aria-labelledby="h-shelf" style="view-transition-name:shelf">'
            f'<h2 id="h-shelf">Waiting shelf <span class="count">{len(rows)}</span></h2><p class="hint">Jobs between '
            f'desks: waiting their turn on the graphics card, queued for the next run, or stopped.</p>{body}</aside>')


def office_page(opened: str = "") -> str:
    """Six workers at their desks, each busy with the jobs at its step or idle, and the waiting shelf. Refreshes
    every 4 s; ?open=<worker> opens that worker's window, which the refresh keeps open."""
    desks, shelf = office_jobs()
    scout = scout_work()
    opened = opened if opened in WORKERS else ""
    at_work = sum(bool(scout if key == "scout" else desks[key]) for key in WORKERS)
    floor = "".join(station(key, desks[key], scout, key == opened) for key in WORKERS)
    return page(f'<style>{OFFICE_CSS}</style><h1>Office</h1><p class="hint">{at_work} of 6 at work · {len(shelf)} '
                'waiting. It updates every 4 seconds; click a worker to see what it is doing.</p>'
                f'<div class="office" style="--t:-{time.time() % 12:.2f}s"><div class="floor">{floor}</div>'
                f'{shelf_panel(shelf)}</div>', refresh=4, title="Office")


class Handler(BaseHTTPRequestHandler):
    timeout = 30  # seconds a socket read or write may stall: a visitor who opens connections and goes quiet frees them

    def log_message(self, *args) -> None:  # page refreshes would flood the console
        pass

    def client(self) -> str:
        """The visitor's address: Tailscale's proxy sets X-Forwarded-For to it (last entry, in case it ever appends);
        straight to this PC, the socket's."""
        return self.headers.get("X-Forwarded-For", "").split(",")[-1].strip() or self.client_address[0]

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
        origins = {f"http://{h}" for h in hosts}
        if public := public_host():  # the Funnel link, if set up
            hosts.add(public)
            origins.add(f"https://{public}")
        origin = self.headers.get("Origin")
        if self.headers.get("Host") not in hosts or (
                self.command == "POST" and origin is not None and origin not in origins):
            return self.send_error(403)
        path = urllib.parse.urlsplit(self.path).path
        # About and Privacy: Google's app listing links to them; fonts: the sign-in page needs them
        public = path in ("/login", "/about", "/privacy") or path.startswith("/fonts/")
        if os.environ.get("DASHBOARD_PASSWORD") and not public and not signed_in(self.headers.get("Cookie", "")):
            return self.redirect("/login")  # with a password set, nothing else answers without a session
        try:
            picked = SimpleCookie(self.headers.get("Cookie", "")).get("channel")
        except CookieError:
            picked = None
        shown = self.form.get("channel")  # the channel the form was shown in wins over the cookie (channel_field)
        _request.channel = channels.get(shown if shown in channels.CHANNELS else picked and picked.value)  # unknown: Lantern
        try:
            method(path.split("/")[1:])
        except Exception as e:
            self.send_error(500, explain=str(e))
            raise  # the console gets the traceback

    def get(self, parts: list[str]) -> None:
        job = find_job(parts[1]) if len(parts) > 1 else None
        if parts == ["login"]:
            self.send_html(login_page()) if os.environ.get("DASHBOARD_PASSWORD") else self.redirect("/")
        elif parts in (["about"], ["privacy"]):
            self.send_html(info_page(parts[0]))
        elif parts == ["analytics"]:
            self.send_html(analytics_page())
        elif parts == ["archive"]:
            self.send_html(archive_page())
        elif parts == ["office"]:
            query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            self.send_html(office_page(query.get("open", "")))
        elif parts == ["settings"]:
            query = urllib.parse.urlsplit(self.path).query
            self.send_html(settings_page(saved=query == "saved", images_saved=query == "images"))
        elif job and parts[0] == "job" and parts[2:] == ["assets.zip"]:
            self.send_zip(job)
        elif parts == [""]:
            query = urllib.parse.urlsplit(self.path).query
            self.send_html(home(picked=query == "pick=all",
                                started=dict(urllib.parse.parse_qsl(query)).get("started", "")))
        elif job and parts[0] == "job" and len(parts) == 2:
            self.send_html(job_page(job))
        elif job and parts[0] == "files" and len(parts) > 2:
            self.send_file(job, urllib.parse.unquote("/".join(parts[2:])))
        elif parts[0] == "fonts" and len(parts) == 2:
            self.send_file(FONTS, urllib.parse.unquote(parts[1]))
        else:
            self.send_error(404)

    def post(self, parts: list[str]) -> None:
        job = find_job(parts[1]) if len(parts) == 3 and parts[0] == "job" else None
        if parts == ["login"]:
            if not os.environ.get("DASHBOARD_PASSWORD"):
                return self.redirect("/")
            if not password_ok(self.form.get("password", ""), self.client()):
                return self.send_html(login_page("Wrong password."), 401)
            self.redirect("/", self.cookie(session(int(time.time()) + SESSION_SECONDS), SESSION_SECONDS))
        elif parts == ["logout"]:
            self.redirect("/login", self.cookie("", 0))
        elif parts == ["settings"]:
            if not os.environ.get("DASHBOARD_PASSWORD"):
                return self.redirect("/")
            new = self.form.get("new", "")
            if not password_ok(self.form.get("current", ""), self.client()):
                return self.send_html(settings_page("Current password is wrong."), 403)
            problem = ("The new password needs 12 or more characters." if len(new) < 12 else
                       "The two new passwords do not match." if new != self.form.get("again") else
                       "No spaces at the start or end, and no line breaks." if new != new.strip() or "\n" in new
                       else "")
            if problem:
                return self.send_html(settings_page(problem), 400)
            set_password(new)  # a new signing key: this device gets a fresh session, every other is signed out
            self.redirect("/settings?saved", self.cookie(session(int(time.time()) + SESSION_SECONDS), SESSION_SECONDS))
        elif parts == ["analytics", "topics"]:  # Gemini's next topics join Up next, skipping names already there
            current = runner._lines(runner.TOPICS)
            have = {l.split(":", 1)[0].strip().casefold() for l in current}
            new = [" ".join(self.form.get(f"topic{n}", "").split())[:200] for n in range(10)]
            new = [t for t in dict.fromkeys(new) if t and t.split(":", 1)[0].strip().casefold() not in have]
            runner.TOPICS.write_text("".join(f"{l}\n" for l in current + new), encoding="utf-8")
            self.redirect("/#topics")
        elif parts == ["settings", "images"]:  # read by pipeline.draw on every image: no restart
            mode = self.form.get("images", "")
            if mode not in IMAGE_CHOICES or (mode != "cloud" and not local_images_ready()):
                return self.send_error(400)
            set_env("LOCAL_IMAGES", mode)
            self.redirect("/settings?images")
        elif parts == ["channel"]:  # the header's switch: this device's channel, for home and its plans
            key = self.form.get("key", "")
            self.redirect("/", self.cookie(key, YEAR, "channel") if key in channels.CHANNELS else "")
        elif parts == ["new"]:
            topic = self.form.get("topic", "").strip()
            if not topic:
                return self.redirect("/")
            job = p.new_job(topic, channel=selected().key)
            runner.start(runner.advance, job)
            self.redirect(f"/job/{job.name}")
        elif parts == ["topics", "start"]:  # Start now: the next daily topic, without waiting for DAILY_TIME
            topics = runner.topics_path(selected().key)
            if self.form.get("version") != fingerprint(read(topics)):  # the daily run took it meanwhile
                return self.redirect("/")
            n = self.form.get("n", "0")  # the topic's place in the list: its own Start now (0, the first, by default)
            topic = runner.pop_topic(topics, int(n)) if n.isdecimal() else None
            if not topic:
                return self.redirect("/")
            job = p.new_job(topic, channel=selected().key)
            runner.start(runner.advance, job)
            self.redirect(f"/?started={job.name}")  # home stays: the topic flies into Working (view transition)
        elif parts == ["topics", "start_all"]:  # Start all: every topic, in order; they take turns on the card
            topics = runner.topics_path(selected().key)
            if self.form.get("version") == fingerprint(read(topics)):  # not from a page the list has moved past
                while topic := runner.pop_topic(topics):
                    runner.start(runner.advance, p.new_job(topic, channel=selected().key))
            self.redirect("/")
        elif parts == ["topics", "suggest"]:
            if self.form.get("version") != fingerprint(read(runner.topics_path(selected().key))):  # e.g. a double click
                return self.send_html(home(), 409)
            runner.suggest(channel=selected().key)  # the home page shows progress until the topics arrive
            self.redirect("/")
        elif parts == ["topics", "remove"]:  # a topic's trash button; a stale page could point at another topic
            topics = runner.topics_path(selected().key)
            n, lines = self.form.get("n", ""), runner._lines(topics)
            if self.form.get("version") == fingerprint(read(topics)) and n.isdecimal() and int(n) < len(lines):
                del lines[int(n)]
                topics.write_text("".join(l + "\n" for l in lines), encoding="utf-8")
            self.redirect("/#topics")
        elif parts == ["find"]:  # Find best: the typed theme, or the channel's niche when the box is empty
            ch = selected()
            theme = " ".join(self.form.get("topic", "").split())[:120]
            default = p.DEFAULT_NICHE if ch.key == channels.DEFAULT else skit.DEFAULT_NICHE
            runner.suggest(theme or read(runner.niche_path(ch.key)).strip() or default, channel=ch.key)
            self.redirect("/")
        elif parts == ["series", "propose"]:  # New season (or Other ideas): Gemini's 3 ideas, in the background
            key = selected().key
            if self.form.get("version") == fingerprint(read(runner.premises_path(key))) and not season_on(key):
                runner.season_work(key, runner.propose_seasons)  # False on a double press: one ask
            self.redirect("/#series")  # a page the panel moved past changes nothing: home shows where it is now
        elif parts == ["series", "new"]:  # a picked idea becomes the season, written in the background
            key, n = selected().key, self.form.get("pick", "")
            picks = runner.premises(key)
            if (self.form.get("version") == fingerprint(read(runner.premises_path(key))) and n.isdecimal()
                    and int(n) < len(picks) and not season_on(key)):
                runner.season_work(key, runner.create_season, picks[int(n)], title=picks[int(n)]["title"])
            self.redirect("/#series")
        elif parts == ["series", "next"]:  # Make next episode: one job a press (runner.new_episode's lock)
            key = selected().key
            try:
                folder = series.current(key)
                if folder and self.form.get("version") != fingerprint(folder.name):
                    raise ValueError("the season changed since this page loaded; here it is now")
                job = runner.new_episode(key)
            # the season is finished, one of its episodes is still being made, or a season.json is broken
            except (OSError, ValueError, KeyError) as e:
                return self.send_html(home(series_error=f"{str(e)[:1].upper()}{str(e)[1:]}."), 409)
            runner.start(runner.advance, job)
            self.redirect(f"/?started={job.name}")  # home stays: the season flies into Working, as Start now's topic
        elif parts == ["niche"]:  # the channel's niche; empty goes back to the default
            niche, path = " ".join(self.form.get("niche", "").split())[:200], runner.niche_path(selected().key)
            if niche:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(niche, encoding="utf-8")
            else:
                path.unlink(missing_ok=True)
            self.redirect("/")
        elif parts == ["jobs"]:  # Approve all, or Regenerate / Delete the ticked jobs: only the jobs the form names
            do = self.form.get("do")
            for job in filter(None, (find_job(k[4:]) for k in self.form if k.startswith("job:"))):
                if do == "approve" and (action := approval(job)):
                    act(job, action, {"script": read(job / "script.txt")})
                elif (do == "regen" and p.get_status(job) in ("done", "rejected") and not clips.is_clip(job)
                      and (topic := read(job / "topic.txt").strip())):
                    score = f" [{v}% viral]" if (v := p.viral(job)) is not None else ""  # the topic keeps its score
                    # the old job stays until you delete it; the new one is on its channel
                    runner.start(runner.advance, p.new_job(topic + score, channel=channels.job_channel(job).key))
                elif do == "delete":
                    runner.delete(job)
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
            self.redirect("/" if parts[2] == "youtube" else f"/job/{job.name}")  # an upload runs on its own: back home
        else:
            self.send_error(404)

    def send_html(self, body: str, status: int = 200) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Cache-Control", "no-store")  # nothing left behind on a shared computer
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_zip(self, job: Path) -> None:
        data = assets_zip(job)
        if data is None:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Disposition", f'attachment; filename="{job.name}.zip"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        for i in range(0, len(data), CHUNK):  # in chunks: timeout caps each write, and a phone may be slow
            self.wfile.write(data[i:i + CHUNK])

    def redirect(self, location: str, cookie: str = "") -> None:
        self.send_response(303)
        self.send_header("Location", location)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def cookie(self, value: str, max_age: int, name: str = "sid") -> str:
        """The session (or channel) cookie: never readable by page scripts, and over the Funnel link only sent over
        HTTPS."""
        https = self.headers.get("Host") == public_host() or self.headers.get("X-Forwarded-Proto") == "https"
        secure = "; Secure" if https else ""
        return f"{name}={value}; Path=/; Max-Age={max_age}; HttpOnly; SameSite=Lax{secure}"

    def send_file(self, base: Path, rel: str) -> None:
        """Serve a file from inside base (a job folder) only, honouring one byte range for video."""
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
        # fonts never change and are public; a job's files stay off shared computers
        self.send_header("Cache-Control", "public, max-age=31536000, immutable" if base == FONTS else "no-store")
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
    check_access()
    try:
        runner.parse_daily_time(os.environ.get("DAILY_TIME"))
    except ValueError as e:
        raise SystemExit(e)  # the message lands in dashboard.log (or the console of "run_web.vbs console"), exit 1
    port = int(os.environ.get("DASHBOARD_PORT") or 8765)
    try:
        server = make_server(port)
    except OSError as e:  # autostart already runs it, and the README says to run run_web.vbs to open it
        if e.errno != errno.EADDRINUSE:
            raise
        url = f"http://127.0.0.1:{port}/"
        print(f"Dashboard already running at {url}")
        browser(url)
        return
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    threading.Thread(target=runner.scheduler, args=(threading.Event(),), daemon=True).start()
    runner.start(runner.resume_all)
    runner.start(runner.export_kits)  # videos finished while an older version ran get their phone copy too
    print(f"Shorts Dashboard: {url}  (stop: Ctrl+C or stop_web.bat)")
    browser(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main((lambda url: None) if "--no-browser" in sys.argv else webbrowser.open)  # --no-browser: started at login
