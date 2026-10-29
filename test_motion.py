import subprocess, tempfile
from pathlib import Path

import motion
import pipeline


def test_one_render_at_a_time_and_cancel_while_waiting():
    # A render waiting on the other channel's still answers Cancel; a failed render frees the lock and says why.
    calls, orig = [], pipeline.run_cmd
    def run(args, cancelled=None, **kw):
        calls.append(args[1])
        return subprocess.CompletedProcess(args, 1, "", "Chrome crashed")
    pipeline.run_cmd = run
    d = Path(tempfile.mkdtemp())
    try:
        motion._lock.acquire()  # the other channel is rendering
        try:
            motion.render(d, d / "video.mp4", cancelled=lambda: True)
            assert False, "a cancel while waiting must stop the wait"
        except pipeline.Cancelled:
            pass
        finally:
            motion._lock.release()
        try:
            motion.render(d, d / "video.mp4")
            assert False
        except RuntimeError as e:
            assert "Chrome crashed" in str(e)
        assert calls == ["render"] and motion._lock.acquire(blocking=False)  # freed after the failure
        motion._lock.release()
        assert not (d / "video.mp4").exists()  # never a half-made video
    finally:
        pipeline.run_cmd = orig


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
