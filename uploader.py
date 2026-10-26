"""Uploads finished videos to YouTube through the Data API. Run once to connect the channel:

    .venv\\Scripts\\python uploader.py

It opens the browser to sign in and saves youtube_token.json. From then on a finished video uploads when you press
Upload to YouTube on its dashboard page, from any device; never by itself.
Needs client_secrets.json (README step 9). After mzu-2410z/yt-automation's uploader.py (MIT).
"""
import re
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

import pipeline as p

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
SECRETS = p.ROOT / "client_secrets.json"
CATEGORY = "24"  # Entertainment


def _youtube():
    creds = Credentials.from_authorized_user_file(str(p.YOUTUBE_TOKEN), SCOPES)
    try:
        creds.refresh(Request())
    except RefreshError as e:
        raise RuntimeError(r"YouTube sign-in expired or was revoked: run .venv\Scripts\python uploader.py again") from e
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def upload(job: Path, on_step=None) -> str:
    """Uploads video.mp4 with the post's title, caption and hashtags, then its thumbnail; returns the video's link.
    The link is saved in youtube.txt first, so a retry never uploads the same video twice."""
    say = on_step or (lambda text: None)
    saved = job / "youtube.txt"
    if saved.exists():
        return saved.read_text(encoding="utf-8").strip()
    youtube = _youtube()
    clean = lambda text: re.sub("[<>]", "", text)  # YouTube rejects angle brackets in titles and descriptions
    body = {"snippet": {"title": clean(p.post_title(job))[:100], "description": clean(p.caption(job))[:5000],
                        "tags": [t.strip().lstrip("#") for t in p._scenes(job)["hashtags"]], "categoryId": CATEGORY},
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
    if not SECRETS.exists():
        raise SystemExit(f"Missing {SECRETS.name}: follow README step 9 first.")
    creds = InstalledAppFlow.from_client_secrets_file(str(SECRETS), SCOPES).run_local_server(port=0)
    p.YOUTUBE_TOKEN.write_text(creds.to_json(), encoding="utf-8")
    print("Connected. Press Upload to YouTube on a finished video's dashboard page to post it.")
