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

import pipeline as p
import runner

JOB_NAME = re.compile(r"[0-9a-z-]+")
# Checked before any filesystem call: no "..", "\", ":" or leading "/", so never a UNC path that leaks the NTLM hash.
FILE_PATH = re.compile(r"[\w-]+(/[\w-]+)*\.\w+", re.ASCII)
RANGE = re.compile(r"bytes=(\d+)-(\d*)")
CHUNK = 256 * 1024
MAX_BODY = 1_000_000  # forms are a script or a topic list, a few KB
REMINDER = ("Before posting: YouTube → Altered content = Yes. Instagram/Facebook → AI info on. "
            "Keep the voice credit line.")
STALE_TOPICS = ("The daily run took a topic since you opened this page — your text is below; "
                "check it and save again.")
NEXT_STATUS = {"approve_script": "script_ok", "approve_images": "images_ok", "posted": "done", "reject": "rejected"}
# No scripts at all, and no framing, so another site can't overlay the buttons (clickjacking).
CSP = "default-src 'self'; style-src 'unsafe-inline'; script-src 'none'; frame-ancestors 'none'"
CSS = """
body { font-family: system-ui, "Segoe UI", sans-serif; max-width: 1100px; margin: 0 auto; padding: 16px;
       line-height: 1.45; color: #222; background: #fff; }
table { border-collapse: collapse; width: 100%; }
th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid #ddd; vertical-align: top; }
textarea { width: 100%; box-sizing: border-box; font: inherit; }
input[type=text] { width: 60%; font: inherit; padding: 4px; }
button { font: inherit; padding: 6px 14px; margin: 6px 6px 6px 0; cursor: pointer; }
form.inline { display: inline; }
.note { background: #fff3cd; border: 1px solid #e0b400; padding: 10px; white-space: pre-wrap; }
.busy { color: #a15c00; font-weight: bold; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 16px; }
.grid img { width: 100%; border-radius: 6px; }
video { max-width: 100%; max-height: 80vh; }
.log { background: #f4f4f4; padding: 10px; white-space: pre-wrap; font-size: 0.9em; }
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


def page(body: str, refresh: int = 0) -> str:
    meta = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Shorts Dashboard</title>'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">{meta}<style>{CSS}</style>'
            f"</head><body>{body}</body></html>")


def button(job: Path, action: str, label: str) -> str:
    return f'<form class="inline" method="post" action="/job/{job.name}/{action}"><button>{label}</button></form>'


def video(job: Path) -> str:
    return f'<p><video controls src="/files/{job.name}/video.mp4"></video></p>' if (job / "video.mp4").exists() else ""


def current_step(job: Path) -> str:
    """Latest progress line without its timestamp, e.g. 'Image 3/8 done'."""
    lines = runner.read_log(job, 1)
    return lines[0].split("  ", 1)[-1] if lines else ""


def fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def home(unsaved: str | None = None) -> str:
    """unsaved: topics text that wasn't saved because topics.txt changed after the form was loaded."""
    topics = read(runner.TOPICS)
    stale = "" if unsaved is None else f'<div class="note">{esc(STALE_TOPICS)}</div>'
    jobs = runner.jobs()[::-1]
    rows = "".join(
        f'<tr><td><a href="/job/{esc(j.name)}">{esc(j.name)}</a></td><td>{esc(p.get_status(j))}</td>'
        f"<td>{esc(next_step(j))}</td><td>{esc(current_step(j) or 'working…') if runner.is_busy(j) else ''}</td>"
        f"<td>{esc(runner.read_note(j))}</td></tr>" for j in jobs)
    return page(
        "<h1>Shorts Dashboard</h1>"
        '<form method="post" action="/new"><input type="text" name="topic" required placeholder="New topic">'
        "<button>Start</button></form>"
        '<h2>Jobs <a href="/">refresh</a></h2>'
        "<table><tr><th>Job</th><th>Status</th><th>Next step</th><th>Busy</th><th>Note</th></tr>"
        f"{rows}</table>"
        "<h2>Daily topics</h2><p>One per line. The daily run takes the first one.</p>"
        f'{stale}<form method="post" action="/topics"><input type="hidden" name="version" value="{fingerprint(topics)}">'
        f'<textarea name="topics" rows="8">{esc(topics if unsaved is None else unsaved)}</textarea>'
        "<button>Save topics</button></form>")  # no auto-refresh: it would wipe half-typed input


def scene_grid(job: Path) -> str:
    images = {i.stem: i for i in p.scene_images(job)}
    cards = []
    for n, scene in enumerate(p._scenes(job)["scenes"], 1):
        img = images.get(f"{n:02d}")
        pic = (f'<img src="/files/{job.name}/scenes/{esc(img.name)}?v={img.stat().st_mtime_ns}" alt="Scene {n}">'
               if img else "")
        cards.append(f'<div>{pic}<p><b>Scene {n}.</b> {esc(scene["narration"])}</p>'
                     f'<form method="post" action="/job/{job.name}/regen"><input type="hidden" name="n" value="{n}">'
                     f'<textarea name="prompt" rows="5">{esc(scene["image_prompt"])}</textarea>'
                     "<button>Regenerate</button></form></div>")
    return f'<div class="grid">{"".join(cards)}</div>'


def job_page(job: Path) -> str:
    status, note = p.get_status(job), runner.read_note(job)
    out = ['<p><a href="/">← All jobs</a></p>', f"<h1>{esc(job.name)}</h1>",
           f"<p>Topic: {esc(read(job / 'topic.txt'))}<br>Status: <b>{esc(status)}</b>, "
           f"next step: {esc(next_step(job))}</p>"]
    if note:
        out.append(f'<div class="note">{esc(note)}</div>')
    busy, lines = runner.is_busy(job), runner.read_log(job)
    if busy:
        since = int(time.time() - (job / "log.txt").stat().st_mtime) if lines else 0
        out.append(f'<p class="busy">Working: {esc(current_step(job) or "starting…")} ({since} s)</p>')
    if lines:
        out.append(f'<h2>Progress</h2><pre class="log">{esc(chr(10).join(lines))}</pre>')
    if busy:
        return page("".join(out), refresh=5)
    mark = len(out)
    try:
        if runner.stalled(job):
            out.append(button(job, "retry", "Retry"))
        if status == "drafted" and (job / "script.txt").exists():
            out.append(f'<form method="post" action="/job/{job.name}/approve_script">'
                       f'<textarea name="script" rows="14">{esc(read(job / "script.txt"))}</textarea>'
                       f'<button>Approve</button><button formaction="/job/{job.name}/save_script">Save</button></form>')
        elif status == "script_ok" and next_step(job) == "await_images":
            out += [scene_grid(job), button(job, "approve_images", "Approve all images")]
        elif status == "rendered":
            out += [video(job), f'<textarea readonly rows="6">{esc(p.caption(job))}</textarea>',
                    f"<p><b>{esc(REMINDER)}</b></p>", button(job, "posted", "Mark posted")]
        elif status in ("done", "rejected"):
            out.append(video(job))
    except Exception as e:  # e.g. a corrupt scenes.json: say why, and keep Reject reachable
        out[mark:] = [f'<div class="note">Can\'t show this step: {esc(repr(e))}</div>', button(job, "retry", "Retry")]
    if runner.allowed("reject", status):
        out.append(button(job, "reject", "Reject"))
    return page("".join(out))


def act(job: Path, action: str, form: dict[str, str]) -> None:
    """Apply one button press. Stale or double submits (the status already moved on) do nothing,
    and so does anything but Reject while a step runs: advance couldn't claim the job, so it would stall."""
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
    if action in NEXT_STATUS:
        p.set_status(job, NEXT_STATUS[action])
    if action in ("approve_script", "approve_images"):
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
        elif parts == ["topics"]:
            topics = self.form.get("topics", "")
            if self.form.get("version") != fingerprint(read(runner.TOPICS)):  # don't re-queue a popped topic
                return self.send_html(home(topics), 409)
            runner.TOPICS.write_text(topics, encoding="utf-8")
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

    def send_file(self, job: Path, rel: str) -> None:
        """Serve a file from inside the job folder only, honouring one byte range so video seeking works."""
        if not FILE_PATH.fullmatch(rel):
            return self.send_error(404)
        path = (job / rel).resolve()
        if not path.is_relative_to(job.resolve()) or not path.is_file():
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
    print(f"Shorts Dashboard: {url}  (Ctrl+C to stop)")
    browser(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
