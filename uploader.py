"""Uploads finished videos to YouTube through the Data API. Run once to connect the channel:

    .venv\\Scripts\\python uploader.py                    (Lantern Tales)
    .venv\\Scripts\\python uploader.py --channel skits    (Roommate Wars)

It opens the browser to sign in and saves that channel's youtube_token.json. From then on a finished video uploads,
with its job's channel token, when you press Upload to YouTube on its dashboard page, from any device; never by itself.
Needs client_secrets.json (README step 9). After mzu-2410z/yt-automation's uploader.py (MIT).
"""
import argparse
import re
import time
import webbrowser
import wsgiref.simple_server
import wsgiref.util
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

import channels
import pipeline as p

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
SECRETS = p.ROOT / "client_secrets.json"
CATEGORY = "24"  # Entertainment
COMEDY = "23"  # Roommate Wars skits


def _youtube(ch: channels.Channel):
    creds = Credentials.from_authorized_user_file(str(channels.token_file(ch)), SCOPES)
    try:
        creds.refresh(Request())
    except RefreshError as e:
        again = "" if ch.key == channels.DEFAULT else f" --channel {ch.key}"
        raise RuntimeError(f"YouTube sign-in expired or was revoked: run .venv\\Scripts\\python uploader.py{again} "
                           "again") from e
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def upload(job: Path, on_step=None) -> str:
    """Uploads video.mp4 with the post's title, caption and hashtags, then its thumbnail; returns the video's link.
    The link is saved in youtube.txt first, so a retry never uploads the same video twice."""
    say = on_step or (lambda text: None)
    saved = job / "youtube.txt"
    if saved.exists():
        return saved.read_text(encoding="utf-8").strip()
    ch = channels.job_channel(job)
    youtube = _youtube(ch)
    if ch.kind == "skit" or (job / "from_episode.json").exists():  # a skit, or a Short cut from an episode
        import skit  # not at the top: it loads the drawing libraries, which a Lantern story's upload never needs
        data = skit.load(job)
        tags, category = data.get("tags", []), COMEDY if ch.kind == "skit" else CATEGORY
    else:
        data = p._scenes(job)
        tags, category = data["hashtags"] + data.get("searched", []), CATEGORY  # + what people type in YouTube search
    title = p.posted_title(job)  # with #shorts and the niche's hashtags
    clean = lambda text: re.sub("[<>]", "", text)  # YouTube rejects angle brackets in titles and descriptions
    body = {"snippet": {"title": clean(title)[:100], "description": clean(p.caption(job))[:5000],  # skit's own
                        "tags": [t.strip().lstrip("#") for t in tags], "categoryId": category},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False,
                       "containsSyntheticMedia": True}}  # YouTube's "altered or synthetic content" label
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=MediaFileUpload(
        str(job / "video.mp4"), mimetype="video/mp4", chunksize=4 * 1024 * 1024, resumable=True))
    try:
        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                say(f"Uploading to YouTube: {int(status.progress() * 100)}%")
    except HttpError as e:
        if b"quotaExceeded" in e.content or b"uploadLimitExceeded" in e.content:
            raise p.QuotaError("YouTube upload limit hit") from e
        raise
    url = f"https://youtube.com/shorts/{response['id']}"
    saved.write_text(url, encoding="utf-8")
    if (job / "thumbnail.jpg").exists():
        try:  # needs a phone-verified channel; the video is up either way
            youtube.thumbnails().set(videoId=response["id"], media_body=MediaFileUpload(
                str(job / "thumbnail.jpg"), mimetype="image/jpeg")).execute()
        except HttpError as e:
            say(f"Thumbnail not set: {e.reason}")
    return url


class Redirect:
    """The local page Google's sign-in sends the browser back to. It keeps listening until that redirect (?code= or
    ?error=) arrives and ignores anything else, such as the browser's speculative connections or its favicon request;
    InstalledAppFlow.run_local_server gave up after the first connection of any kind."""

    def __init__(self):
        self.uri = ""
        self.server = wsgiref.simple_server.make_server("127.0.0.1", 0, self.app, handler_class=_Quiet)
        self.server.timeout = 1  # seconds per wait, so wait() can watch its deadline

    def app(self, environ, start):
        if re.search(r"(^|&)(code|error)=", environ.get("QUERY_STRING", "")):
            self.uri = wsgiref.util.request_uri(environ)
            start("200 OK", [("Content-Type", "text/plain; charset=utf-8")])
            return ["Signed in. You can close this tab and go back to the terminal.".encode()]
        start("404 Not Found", [("Content-Type", "text/plain")])
        return [b""]

    def wait(self, seconds: float) -> str:
        """The redirect's full URI; TimeoutError if none came in `seconds`."""
        deadline = time.monotonic() + seconds
        try:
            while not self.uri and time.monotonic() < deadline:
                self.server.handle_request()
        finally:
            self.server.server_close()
        if not self.uri:
            raise TimeoutError(f"No sign-in arrived in {seconds:.0f} s; run this again.")
        return self.uri


class _Quiet(wsgiref.simple_server.WSGIRequestHandler):
    def log_message(self, *args):  # no request lines in the terminal
        pass


def sign_in(minutes: float = 60) -> Credentials:
    """Google's browser sign-in, waiting up to `minutes` for the user to finish it."""
    redirect = Redirect()
    flow = InstalledAppFlow.from_client_secrets_file(str(SECRETS), SCOPES)
    flow.redirect_uri = f"http://127.0.0.1:{redirect.server.server_port}/"  # the address it listens on, not ::1
    url, _ = flow.authorization_url(access_type="offline", prompt="consent")
    print(f"Sign in on this PC (the link only works here):\n{url}", flush=True)
    webbrowser.open(url)
    # oauthlib refuses plain http; the redirect never leaves this PC, as in run_local_server
    flow.fetch_token(authorization_response=redirect.wait(minutes * 60).replace("http://", "https://", 1))
    return flow.credentials


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Sign in to one channel's YouTube account and save its token.")
    ap.add_argument("--channel", choices=list(channels.CHANNELS), default=channels.DEFAULT)
    ch = channels.get(ap.parse_args().channel)
    if not SECRETS.exists():
        raise SystemExit(f"Missing {SECRETS.name}: follow README step 9 first.")
    creds = sign_in()
    token = channels.token_file(ch)
    token.parent.mkdir(parents=True, exist_ok=True)
    token.write_text(creds.to_json(), encoding="utf-8")
    print(f"Connected {ch.name}. Press Upload to YouTube on a finished video's dashboard page to post it.")
