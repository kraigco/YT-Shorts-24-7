"""Uploads finished videos to YouTube through the Data API. Run once to connect the channel:

    .venv\\Scripts\\python uploader.py                    (Lantern Tales)
    .venv\\Scripts\\python uploader.py --channel skits    (Roommate Wars)

It opens the browser to sign in and saves that channel's youtube_token.json. From then on a finished video uploads,
with its job's channel token, when you press Upload to YouTube on its dashboard page, from any device; never by itself.
Needs client_secrets.json (README step 9). After mzu-2410z/yt-automation's uploader.py (MIT).
"""
import argparse
import json
import re
import time
import webbrowser
import wsgiref.simple_server
import wsgiref.util
from pathlib import Path

import httplib2
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

import channels
import pipeline as p

# youtube alone: it uploads and makes an episode's season playlist (playlists.insert and playlistItems.insert take
# no less), so one sign-in asks one permission. A token signed in before keeps the scopes it was granted (it is read
# with its own), so it keeps uploading until uploader.py is run again.
SCOPES = ["https://www.googleapis.com/auth/youtube"]
SECRETS = p.ROOT / "client_secrets.json"
CATEGORY = "24"  # Entertainment
COMEDY = "23"  # Roommate Wars skits


def _sign_in(ch: channels.Channel) -> str:
    """The command that signs the channel in again."""
    return ".venv\\Scripts\\python uploader.py" + ("" if ch.key == channels.DEFAULT else f" --channel {ch.key}")


def _youtube(ch: channels.Channel):
    creds = Credentials.from_authorized_user_file(str(channels.token_file(ch)))
    try:
        creds.refresh(Request())
    except RefreshError as e:
        raise RuntimeError(f"YouTube sign-in expired or was revoked: run {_sign_in(ch)} again") from e
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def add_to_playlist(youtube, folder: Path, video_id: str) -> str:
    """Adds the video to its season's playlist (folder: the season's), made public and titled after the season by the
    first episode's upload and kept in season.json's playlist_id; returns the playlist's id."""
    import series  # not at the top: it loads the drawing libraries, which a Short's upload never needs
    season = series.load(folder)
    playlist = season.get("playlist_id")
    if not playlist:
        playlist = youtube.playlists().insert(part="snippet,status", body={
            "snippet": {"title": season["title"]}, "status": {"privacyStatus": "public"}}).execute()["id"]
        series.save(folder, {**series.load(folder), "playlist_id": playlist})  # read again: keeps a new record
    youtube.playlistItems().insert(part="snippet", body={"snippet": {
        "playlistId": playlist, "resourceId": {"kind": "youtube#video", "videoId": video_id}}}).execute()
    return playlist


def _link_shorts(job: Path, url: str) -> None:
    """The episode's link at the end of the description of each Short cut from it (episode_shorts.py) that isn't
    posted yet; never twice. A broken or half-made Short (its from_episode.json or skit.json unreadable) is skipped."""
    for marker in p.JOBS.glob("*/from_episode.json"):
        short = marker.parent
        try:
            if (json.loads(marker.read_text(encoding="utf-8"))["episode_job"] != job.name
                    or (short / "youtube.txt").exists()):
                continue
            data = json.loads((short / "skit.json").read_text(encoding="utf-8"))
            if url not in data.get("description", ""):
                data["description"] = f"{data.get('description', '')}\n\nFull episode: {url}"
                (short / "skit.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:  # never in the way of the playlist add
            continue


def _into_season(job: Path, youtube, url: str) -> str:
    """An uploaded episode's last steps: its link in its Shorts, then into its season's playlist, playlist.txt marking
    it done. A failed playlist add (YouTube's refusal or the network) is a RuntimeError that says so: the video stays
    up, and the next press of Upload to YouTube only adds it again."""
    import series
    _link_shorts(job, url)
    try:
        playlist = add_to_playlist(youtube, series.season_of(job)[0], url.rsplit("=", 1)[1])
    except (HttpError, OSError, httplib2.HttpLib2Error) as e:  # YouTube's refusal, or the network (timeout, reset)
        if isinstance(e, HttpError) and b"insufficientPermissions" in e.content:
            raise RuntimeError(f"The video is up ({url}), but this YouTube sign-in can't add it to the season's "
                               f"playlist. Run {_sign_in(channels.job_channel(job))} on the PC to sign in again, then "
                               "press Upload to YouTube again to finish") from e
        why = e.reason if isinstance(e, HttpError) else str(e) or type(e).__name__
        raise RuntimeError(f"The video is up ({url}), but adding it to the season's playlist failed: {why}. Press "
                           "Upload to YouTube again to add it; the video won't upload twice") from e
    (job / "playlist.txt").write_text(playlist, encoding="utf-8")
    return url


def upload(job: Path, on_step=None) -> str:
    """Uploads video.mp4 with the post's title, caption and hashtags, then its thumbnail; returns the video's link.
    The link is saved in youtube.txt first, so a retry never uploads the same video twice. A long-form episode
    (episode.json) then goes into its season's playlist (_into_season); a retry after that failed only adds it."""
    say = on_step or (lambda text: None)
    saved, episode = job / "youtube.txt", (job / "episode.json").exists()
    if saved.exists():
        url = saved.read_text(encoding="utf-8").strip()
        return url if p.uploaded(job) else _into_season(job, _youtube(channels.job_channel(job)), url)
    ch = channels.job_channel(job)
    youtube = _youtube(ch)
    if episode:  # a long-form episode, on either channel: its script's tags
        tags, category = p._episode(job)[0]["tags"], COMEDY if ch.kind == "skit" else CATEGORY
    elif ch.kind == "skit" or (job / "from_episode.json").exists():  # a skit, or a Short cut from an episode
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
    url = f"https://youtube.com/{'watch?v=' if episode else 'shorts/'}{response['id']}"
    saved.write_text(url, encoding="utf-8")
    if (job / "thumbnail.jpg").exists():
        try:  # needs a phone-verified channel; the video is up either way
            youtube.thumbnails().set(videoId=response["id"], media_body=MediaFileUpload(
                str(job / "thumbnail.jpg"), mimetype="image/jpeg")).execute()
        except HttpError as e:
            say(f"Thumbnail not set: {e.reason}")
    return _into_season(job, youtube, url) if episode else url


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
