"""Uploads finished videos to YouTube through the Data API. Run once to connect the channel:

    .venv\\Scripts\\python uploader.py                    (Lantern Tales)
    .venv\\Scripts\\python uploader.py --channel skits    (Roommate Wars)

It opens the browser to sign in and saves that channel's youtube_token.json. From then on a finished video uploads,
with its job's channel token, when you press Upload to YouTube on its dashboard page, from any device; never by itself.
Needs client_secrets.json (README step 9). After mzu-2410z/yt-automation's uploader.py (MIT).
"""
import argparse
import re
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
    if ch.kind == "skit":
        import skit  # not at the top: it loads the drawing libraries, which a Lantern upload never needs
        data = skit.load(job)
        title, tags, category = data["title"].strip(), data.get("tags", []), COMEDY
    else:
        title, tags, category = p.post_title(job), p._scenes(job)["hashtags"], CATEGORY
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


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Sign in to one channel's YouTube account and save its token.")
    ap.add_argument("--channel", choices=list(channels.CHANNELS), default=channels.DEFAULT)
    ch = channels.get(ap.parse_args().channel)
    if not SECRETS.exists():
        raise SystemExit(f"Missing {SECRETS.name}: follow README step 9 first.")
    creds = InstalledAppFlow.from_client_secrets_file(str(SECRETS), SCOPES).run_local_server(port=0)
    token = channels.token_file(ch)
    token.parent.mkdir(parents=True, exist_ok=True)
    token.write_text(creds.to_json(), encoding="utf-8")
    print(f"Connected {ch.name}. Press Upload to YouTube on a finished video's dashboard page to post it.")
