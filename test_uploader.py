import json, socket, tempfile, threading, urllib.error, urllib.request
from pathlib import Path
from types import SimpleNamespace

import pipeline
import uploader


class FakeYouTube:
    """The YouTube client, stubbed: records each insert and thumbnail call, never touches the network."""
    def __init__(self):
        self.inserted, self.thumbs = [], []

    def videos(self):
        return self

    def thumbnails(self):
        return self

    def insert(self, part, body, media_body):
        self.inserted.append((part, body, media_body))
        return self

    def next_chunk(self):
        return None, {"id": "vid1"}

    def set(self, videoId, media_body):
        self.thumbs.append((videoId, media_body))
        return self

    def execute(self):
        return {}


def stub_youtube():
    """Credentials, build and MediaFileUpload swapped for fakes; returns the token paths read, the client, restore."""
    tokens, yt = [], FakeYouTube()
    creds = type("Creds", (), {"refresh": lambda self, request: None})()
    orig = (uploader.Credentials, uploader.build, uploader.MediaFileUpload)
    read = lambda path, scopes: tokens.append(Path(path)) or creds
    uploader.Credentials = SimpleNamespace(from_authorized_user_file=read)
    uploader.build = lambda *a, **kw: yt
    uploader.MediaFileUpload = lambda path, **kw: ("media", Path(path).name, kw.get("mimetype"))
    def restore():
        uploader.Credentials, uploader.build, uploader.MediaFileUpload = orig
    return tokens, yt, restore


def test_skit_upload_uses_skit_token_and_comedy():
    job = Path(tempfile.mkdtemp())
    (job / "channel.txt").write_text("skits", encoding="utf-8")
    sk = {"title": "The fridge <that> screamed", "description": "Ben never saw it.", "tags": ["#prank", "roommates"],
          "lines": []}
    (job / "skit.json").write_text(json.dumps(sk), encoding="utf-8")
    (job / "thumbnail.jpg").write_bytes(b"jpg")
    tokens, yt, restore = stub_youtube()
    try:
        url = uploader.upload(job)
    finally:
        restore()
    assert tokens == [pipeline.ROOT / "channels" / "skits" / "youtube_token.json"]
    (part, body, media), = yt.inserted
    assert body["snippet"] == {"title": "The fridge that screamed #shorts #viralshorts #prank #roommates",
                               "description": "The fridge that screamed\n\nBen never saw it.\n\n#prank #roommates",
                               "tags": ["prank", "roommates"], "categoryId": "23"}  # Comedy
    assert body["status"]["selfDeclaredMadeForKids"] is False and body["status"]["privacyStatus"] == "public"
    assert media == ("media", "video.mp4", "video/mp4")
    assert yt.thumbs == [("vid1", ("media", "thumbnail.jpg", "image/jpeg"))]  # the code-drawn thumbnail
    assert url == "https://youtube.com/shorts/vid1" == (job / "youtube.txt").read_text(encoding="utf-8")


def test_episode_short_upload_uses_skit_json():
    # A Lantern Short cut from an episode: Lantern's token and category, its post from skit.json.
    job = Path(tempfile.mkdtemp())  # no channel.txt: Lantern's
    (job / "from_episode.json").write_text('{"season": "survive-the-mothman", "n": 3, "episode_job": "ep"}')
    (job / "skit.json").write_text(json.dumps({"title": "Mothman Legend: who is behind you?", "description": "Run.",
                                               "tags": ["LanternTales", "mothman"], "lines": []}), encoding="utf-8")
    tokens, yt, restore = stub_youtube()
    try:
        uploader.upload(job)
    finally:
        restore()
    assert tokens == [pipeline.ROOT / "youtube_token.json"]
    (part, body, media), = yt.inserted
    assert body["snippet"] == {"title": "Mothman Legend: who is behind you? #shorts #viralshorts #mothman",
                               "description": "Mothman Legend: who is behind you?\n\nRun.\n\n#LanternTales #mothman",
                               "tags": ["LanternTales", "mothman"], "categoryId": "24"}  # Entertainment


def test_lantern_upload_unchanged():
    job = Path(tempfile.mkdtemp())  # no channel.txt: a Lantern job, as every job before the switch
    (job / "scenes.json").write_text(json.dumps({"title": " Mothman: the bridge omen ", "hashtags": ["#mothman", "wv "],
                                                 "description": "Seen at Point Pleasant.\nFormat: POV", "scenes": [],
                                                 "searched": ["mothman sightings"]}),  # YouTube's autocomplete: tags
                                     encoding="utf-8")
    tokens, yt, restore = stub_youtube()
    try:
        uploader.upload(job)
    finally:
        restore()
    assert tokens == [pipeline.ROOT / "youtube_token.json"]
    assert yt.inserted == [("snippet,status", {
        "snippet": {"title": "Mothman: the bridge omen #shorts #viralshorts #mothman #wv",
                    "description": "Seen at Point Pleasant.\nFormat: POV",
                    "tags": ["mothman", "wv", "mothman sightings"], "categoryId": "24"},
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}},
        ("media", "video.mp4", "video/mp4"))]
    assert yt.thumbs == []  # no thumbnail.jpg: none set


def test_sign_in_waits_past_stray_connections():
    # The browser opens a speculative connection and asks for a favicon before Google's redirect arrives;
    # run_local_server gave up on the first of those ("Timed out waiting for response"), so the sign-in never saved.
    redirect = uploader.Redirect()
    port = redirect.server.server_port

    def browser():
        socket.create_connection(("127.0.0.1", port)).close()
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/favicon.ico", timeout=5)
        except urllib.error.HTTPError:
            pass
        urllib.request.urlopen(f"http://127.0.0.1:{port}/?state=s&code=abc&scope=x", timeout=5).read()

    threading.Thread(target=browser, daemon=True).start()
    uri = redirect.wait(10)
    assert "code=abc" in uri and "state=s" in uri, uri
    try:
        uploader.Redirect().wait(1)
        raise AssertionError("no redirect must time out")
    except TimeoutError:
        pass


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
