import json, socket, tempfile, threading, urllib.error, urllib.request
from pathlib import Path
from types import SimpleNamespace

import pipeline
import uploader


class FakeYouTube:
    """The YouTube client, stubbed: records each insert, thumbnail and playlist call, never touches the network.
    Videos get ids vid1, vid2…, playlists PL1, PL2…; an error put in fail_items raises at the next playlist add."""
    def __init__(self):
        self.inserted, self.thumbs, self.lists, self.items, self.fail_items = [], [], [], [], []

    def videos(self):
        return self

    def thumbnails(self):
        return self

    def insert(self, part, body, media_body):
        self.inserted.append((part, body, media_body))
        return self

    def next_chunk(self):
        return None, {"id": f"vid{len(self.inserted)}"}

    def playlists(self):
        return SimpleNamespace(insert=lambda part, body: SimpleNamespace(
            execute=lambda: self.lists.append(body) or {"id": f"PL{len(self.lists)}"}))

    def playlistItems(self):
        def execute(body):
            if self.fail_items:
                raise self.fail_items.pop()
            self.items.append(body)
            return {}
        return SimpleNamespace(insert=lambda part, body: SimpleNamespace(execute=lambda: execute(body)))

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
    # A token is read with the scopes it was granted (none forced): an older upload-only one still refreshes.
    read = lambda path, scopes=None: tokens.append(Path(path) if scopes is None else (Path(path), scopes)) or creds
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
                               "description": "Mothman Legend: who is behind you?\n\nRun.\n\n#LanternTales #mothman"
                                              f"\n\n{pipeline.CREDIT}",  # no engine.txt: Pocket's, as an episode's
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


def test_episode_upload_and_playlist():
    # A long-form episode: its own title and description (no #shorts), its tags and channel's category, a watch link;
    # then into its season's playlist, made public by the first episode's upload and kept in season.json.
    import shutil
    import series
    from test_episode_shorts import made_episode
    assert uploader.SCOPES == ["https://www.googleapis.com/auth/youtube"]  # one permission: uploads and playlists
    for lantern in (True, False):
        with made_episode(lantern) as (job, folder, started):
            (job / "thumbnail.jpg").write_bytes(b"jpg")
            ep4 = shutil.copytree(job, job.parent / f"{job.name}-4")
            (ep4 / "episode.json").write_text(json.dumps({"season": folder.name, "n": 4}), encoding="utf-8")
            tokens, yt, restore = stub_youtube()
            try:
                urls = [uploader.upload(job), uploader.upload(ep4)]
            finally:
                restore()
            assert urls == ["https://youtube.com/watch?v=vid1", "https://youtube.com/watch?v=vid2"]
            assert (job / "youtube.txt").read_text(encoding="utf-8") == urls[0]
            (part, body, media), _ = yt.inserted
            title = series.load(folder)["title"]
            assert body["snippet"] == {"title": f"{title} Ep. 3: Day 12-16 | The lights over the bunkers",
                                       "description": pipeline.caption(job), "tags": ["LanternTales", "Mothman"],
                                       "categoryId": "24" if lantern else "23"}
            assert "Chapters:\n00:00 " in body["snippet"]["description"]
            assert body["status"] == {"privacyStatus": "public", "selfDeclaredMadeForKids": False,
                                      "containsSyntheticMedia": True}
            assert media == ("media", "video.mp4", "video/mp4") and yt.thumbs[0][0] == "vid1"
            assert yt.lists == [{"snippet": {"title": title}, "status": {"privacyStatus": "public"}}]  # made once
            assert yt.items == [{"snippet": {"playlistId": "PL1", "resourceId": {"kind": "youtube#video", "videoId": v}}}
                                for v in ("vid1", "vid2")]
            assert series.load(folder)["playlist_id"] == "PL1"
            assert (job / "playlist.txt").read_text(encoding="utf-8") == "PL1" and pipeline.uploaded(job)


def test_playlist_failure_keeps_video():
    # Review Focus 5: the video is up but the playlist add fails (quota, network). Its link stays saved and the error
    # says what happened; the next press never uploads it again, only adds it to the playlist.
    import httplib2
    import series
    from test_episode_shorts import made_episode
    with made_episode() as (job, folder, started):
        tokens, yt, restore = stub_youtube()
        yt.fail_items.append(uploader.HttpError(httplib2.Response({"status": 403}), json.dumps({"error": {
            "errors": [{"reason": "quotaExceeded"}], "message": "The request cannot be completed."}}).encode()))
        try:
            try:
                uploader.upload(job)
                raise AssertionError("a failed playlist add must say so")
            except RuntimeError as e:
                assert str(e).startswith("The video is up (https://youtube.com/watch?v=vid1)") and "playlist" in str(e)
                assert "Upload to YouTube again" in str(e) and "The request cannot be completed." in str(e), e
            assert (job / "youtube.txt").read_text(encoding="utf-8") == "https://youtube.com/watch?v=vid1"
            assert not (job / "playlist.txt").exists() and not pipeline.uploaded(job)
            assert series.load(folder)["playlist_id"] == "PL1"  # the playlist was made: kept, never made twice
            assert uploader.upload(job) == "https://youtube.com/watch?v=vid1"  # the next press
            assert uploader.upload(job) == "https://youtube.com/watch?v=vid1"  # and one more: nothing left to do
        finally:
            restore()
        assert len(yt.inserted) == 1 and len(yt.lists) == 1 and len(tokens) == 2  # the last press needs no sign-in
        assert [i["snippet"]["resourceId"]["videoId"] for i in yt.items] == ["vid1"]
        assert (job / "playlist.txt").read_text(encoding="utf-8") == "PL1"
        # The network dropping mid-add says the same; a token from before playlists says to sign in again.
        scopes = uploader.HttpError(httplib2.Response({"status": 403}), json.dumps({"error": {
            "errors": [{"reason": "insufficientPermissions"}], "message": "insufficient scopes"}}).encode())
        for error, says in ((ConnectionResetError("connection reset"), "connection reset"),
                            (httplib2.ServerNotFoundError("no server"), "no server"),
                            (scopes, "this YouTube sign-in can't add it to the season's playlist. Run "
                                     r".venv\Scripts\python uploader.py")):
            (job / "playlist.txt").unlink(missing_ok=True)
            tokens, yt, restore = stub_youtube()
            yt.fail_items.append(error)
            try:
                uploader.upload(job)
                raise AssertionError(f"{error!r} must say so")
            except RuntimeError as e:
                assert str(e).startswith("The video is up (https://youtube.com/watch?v=vid1)") and says in str(e), e
            finally:
                restore()
            assert not yt.inserted and not (job / "playlist.txt").exists()  # never a second video


def test_shorts_get_episode_link():
    # Once the episode is up, each Short cut from it that isn't posted yet points to it; a posted Short, or one of
    # another episode, is never touched, and a retry never adds the link twice. A broken or half-made Short is
    # skipped, never stopping the playlist add.
    import episode_shorts
    from test_episode_shorts import made_episode
    with made_episode() as (job, folder, started):
        fresh, posted = episode_shorts.make_shorts(job)
        (posted / "youtube.txt").write_text("https://youtube.com/shorts/old", encoding="utf-8")
        other = pipeline.new_job("Another episode's Short", status=None)
        (other / "from_episode.json").write_text(json.dumps({"season": folder.name, "n": 2, "episode_job": "x"}))
        (other / "skit.json").write_text((fresh / "skit.json").read_text(encoding="utf-8"), encoding="utf-8")
        (pipeline.new_job("Broken marker", status=None) / "from_episode.json").write_text("{not json")
        (pipeline.new_job("No skit yet", status=None) / "from_episode.json").write_text(
            json.dumps({"season": folder.name, "n": 3, "episode_job": job.name}))
        before = {s: (s / "skit.json").read_bytes() for s in (posted, other)}
        tokens, yt, restore = stub_youtube()
        try:
            url = uploader.upload(job)
            uploader._link_shorts(job, url)  # a retry
        finally:
            restore()
        data = json.loads((fresh / "skit.json").read_text(encoding="utf-8"))
        assert data["description"] == f"You are not alone.\n\nFull episode: {url}"
        assert f"Full episode: {url}" in pipeline.caption(fresh)
        assert all((s / "skit.json").read_bytes() == b for s, b in before.items())
        assert (job / "playlist.txt").exists() and len(yt.items) == 1  # added to the playlist all the same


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
