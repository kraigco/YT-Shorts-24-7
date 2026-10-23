import http.client, json, tempfile, threading, urllib.parse
from contextlib import contextmanager
from pathlib import Path

import pipeline, runner, web
from pipeline import get_status, new_job, set_status


@contextmanager
def dashboard():
    """Real server on an ephemeral port; JOBS and topics in a temp dir; runner.start only records calls."""
    d = Path(tempfile.mkdtemp())
    orig = (pipeline.JOBS, runner.TOPICS, runner.start)
    pipeline.JOBS, runner.TOPICS = d, d / "topics.txt"
    started = []
    runner.start = lambda fn, *args: started.append((fn, *args))
    server = web.make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]

    def call(method, path, form=None, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        headers = {"Host": f"127.0.0.1:{port}", **{k.replace("_", "-"): v for k, v in headers.items()}}
        body = None
        if form is not None:
            body = urllib.parse.urlencode(form)
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        conn.request(method, path, body, headers)
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp, data

    try:
        yield call, started, port
    finally:
        server.shutdown()
        server.server_close()
        pipeline.JOBS, runner.TOPICS, runner.start = orig


GOOD = {"title": "T", "hashtags": ["a"],
        "scenes": [{"narration": f"<b>n{i}</b>", "image_prompt": f"p{i}"} for i in range(6)]}


def test_escapes_untrusted_text():
    with dashboard() as (call, started, port):
        job = new_job("<img src=x onerror=alert(3)>")
        (job / "script.txt").write_text("<script>alert(1)</script>", encoding="utf-8")
        runner.note(job, "<i>quota</i>")
        runner.TOPICS.write_text("</textarea><script>alert(2)</script>\n", encoding="utf-8")
        for path in ("/", f"/job/{job.name}"):
            resp, body = call("GET", path)
            text = body.decode()
            assert resp.status == 200 and "<script>alert" not in text and "<img src=x" not in text, path
            assert "&lt;i&gt;quota&lt;/i&gt;" in text and "<i>quota" not in text, path
        assert "&lt;script&gt;alert(1)" in call("GET", f"/job/{job.name}")[1].decode()
        assert "&lt;/textarea&gt;" in call("GET", "/")[1].decode()


def test_cross_site_post_blocked():
    with dashboard() as (call, started, port):
        resp, _ = call("POST", "/new", {"topic": "Evil"}, Origin="http://evil.example")
        assert resp.status == 403 and runner.jobs() == [] and started == []
        resp, _ = call("POST", "/new", {"topic": "Good one"}, Origin=f"http://127.0.0.1:{port}")
        [job] = runner.jobs()
        assert resp.status == 303 and resp.getheader("Location") == f"/job/{job.name}"
        assert started == [(runner.advance, job)]
        resp, _ = call("POST", "/new", {"topic": "No origin"})  # forms without Origin still work
        assert resp.status == 303 and len(runner.jobs()) == 2


def test_bad_host_blocked():
    with dashboard() as (call, started, port):
        job = new_job("x")
        for host in ("evil.example", f"evil.example:{port}", f"127.0.0.1:{port + 1}"):
            assert call("GET", "/", Host=host)[0].status == 403
            assert call("GET", f"/job/{job.name}", Host=host)[0].status == 403
            assert call("POST", "/new", {"topic": "y"}, Host=host)[0].status == 403
        assert len(runner.jobs()) == 1
        assert call("GET", "/", Host=f"localhost:{port}")[0].status == 200


def test_path_traversal_404():
    with dashboard() as (call, started, port):
        job = new_job("x")
        (pipeline.JOBS / "pipeline.py").write_text("secret")  # sibling of the job folder
        (pipeline.JOBS / "nostatus").mkdir()
        (pipeline.JOBS / "nostatus" / "a.txt").write_text("a")
        (pipeline.JOBS / "Bad_Name").mkdir()
        (pipeline.JOBS / "Bad_Name" / "status").write_text("drafted")
        for path in ("/job/Bad_Name", "/files/Bad_Name/status",f"/files/{job.name}/../pipeline.py", f"/files/{job.name}/%2e%2e/pipeline.py",
                     f"/files/{job.name}/%2e%2e/%2e%2e/pipeline.py", f"/files/{job.name}/..%5cpipeline.py",
                     f"/files/{job.name}/missing.png", f"/files/{job.name}/", "/files/nostatus/a.txt",
                     "/job/../x", "/job/nostatus", "/job/UPPER", "/nope"):
            resp, body = call("GET", path)
            assert resp.status == 404 and b"secret" not in body and b"drafted" not in body, path
        assert call("GET", f"/files/{job.name}/topic.txt")[1] == b"x"


def test_video_range():
    with dashboard() as (call, started, port):
        job = new_job("x")
        data = bytes(i % 251 for i in range(1000))
        (job / "video.mp4").write_bytes(data)
        resp, body = call("GET", f"/files/{job.name}/video.mp4", Range="bytes=10-19")
        assert resp.status == 206 and body == data[10:20]
        assert resp.getheader("Content-Range") == "bytes 10-19/1000"
        assert resp.getheader("Accept-Ranges") == "bytes"
        resp, body = call("GET", f"/files/{job.name}/video.mp4", Range="bytes=990-")
        assert resp.status == 206 and body == data[990:] and resp.getheader("Content-Range") == "bytes 990-999/1000"
        resp, body = call("GET", f"/files/{job.name}/video.mp4")
        assert resp.status == 200 and body == data and resp.getheader("Content-Type") == "video/mp4"
        assert call("GET", f"/files/{job.name}/video.mp4", Range="bytes=2000-")[0].status == 416


def test_stale_action_ignored():
    with dashboard() as (call, started, port):
        job = new_job("x")
        set_status(job, "rendered")
        resp, _ = call("POST", f"/job/{job.name}/approve_script", {"script": "new"})
        assert resp.status == 303 and resp.getheader("Location") == f"/job/{job.name}"
        assert get_status(job) == "rendered" and not (job / "script.txt").exists() and started == []
        resp, _ = call("POST", f"/job/{job.name}/bogus", {})
        assert resp.status == 303 and get_status(job) == "rendered"


def test_approve_script_saves_edit():
    with dashboard() as (call, started, port):
        job = new_job("x")
        (job / "script.txt").write_text("old", encoding="utf-8")
        assert 'name="script"' in call("GET", f"/job/{job.name}")[1].decode()
        call("POST", f"/job/{job.name}/save_script", {"script": "draft\r\ntwo"})
        assert (job / "script.txt").read_text() == "draft\ntwo" and get_status(job) == "drafted"  # no \r\r\n
        call("POST", f"/job/{job.name}/approve_script", {"script": "  "})  # blank must not wipe the script
        assert (job / "script.txt").read_text() == "draft\ntwo" and get_status(job) == "drafted"
        resp, _ = call("POST", f"/job/{job.name}/approve_script", {"script": "Once, a keeper said “no”."})
        assert resp.status == 303 and get_status(job) == "script_ok"
        assert (job / "script.txt").read_text(encoding="utf-8") == "Once, a keeper said “no”."
        assert started == [(runner.advance, job)]


def test_scene_grid_and_regen():
    with dashboard() as (call, started, port):
        job = new_job("x")
        set_status(job, "script_ok")
        (job / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
        (job / "scenes").mkdir()
        for n in range(1, 7):
            (job / "scenes" / f"{n:02d}.png").write_bytes(b"png")
        text = call("GET", f"/job/{job.name}")[1].decode()
        assert f'src="/files/{job.name}/scenes/02.png?v=' in text and "&lt;b&gt;n1&lt;/b&gt;" in text
        assert ">p1</textarea>" in text and "approve_images" in text
        call("POST", f"/job/{job.name}/regen", {"n": "2", "prompt": "a lighthouse"})
        call("POST", f"/job/{job.name}/regen", {"n": "99", "prompt": "out of range"})
        assert started == [(runner.regen_scene, job, 2, "a lighthouse")]
        call("POST", f"/job/{job.name}/approve_images", {})
        assert get_status(job) == "images_ok" and started[-1] == (runner.advance, job)


def test_retry_only_when_stalled():
    with dashboard() as (call, started, port):
        job = new_job("x")  # drafted with no script yet: stalled
        assert "/retry" in call("GET", f"/job/{job.name}")[1].decode()
        call("POST", f"/job/{job.name}/retry", {})
        assert started == [(runner.advance, job)]
        (job / "script.txt").write_text("s")  # waiting for a human now, not stalled
        call("POST", f"/job/{job.name}/retry", {})
        assert len(started) == 1


def test_posted_reject_and_topics():
    with dashboard() as (call, started, port):
        job = new_job("x")
        set_status(job, "rendered")
        (job / "scenes.json").write_text(json.dumps(GOOD), encoding="utf-8")
        (job / "video.mp4").write_bytes(b"v")
        text = call("GET", f"/job/{job.name}")[1].decode()
        assert f'src="/files/{job.name}/video.mp4"' in text and pipeline.CREDIT in text and "Altered content" in text
        call("POST", f"/job/{job.name}/posted", {})
        assert get_status(job) == "done"
        call("POST", f"/job/{job.name}/reject", {})  # not allowed once done
        assert get_status(job) == "done"
        other = new_job("y")
        call("POST", f"/job/{other.name}/reject", {})
        assert get_status(other) == "rejected"
        call("POST", "/topics", {"topics": "One\r\nTwo\r\n"})
        assert runner.TOPICS.read_text(encoding="utf-8") == "One\nTwo\n"


def test_home_never_refreshes():
    # Home has input boxes; an auto-refresh while a job renders would wipe half-typed topics.
    with dashboard() as (call, started, port):
        job = new_job("busy one")
        runner.BUSY.add(job.name)
        try:
            body = call("GET", "/")[1].decode()
        finally:
            runner.BUSY.discard(job.name)
        assert 'http-equiv="refresh"' not in body and "working" in body


def test_second_server_cannot_share_port():
    a = web.make_server(0)
    try:
        web.make_server(a.server_address[1])
        assert False, "two dashboards would both run the scheduler"
    except OSError:
        pass
    finally:
        a.server_close()


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
