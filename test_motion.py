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

        def slow(args, cancelled=None, **kw):  # a render past its deadline is stopped like a Cancel
            if cancelled():
                raise pipeline.Cancelled("cancelled")
            return subprocess.CompletedProcess(args, 1, "", "never reached")
        pipeline.run_cmd = slow
        try:
            motion.render(d, d / "video.mp4", timeout=-1)  # an episode passes its own, longer deadline
            assert False, "past the deadline"
        except RuntimeError as e:
            assert "took over" in str(e), e
        try:
            motion.render(d, d / "video.mp4")  # the Shorts' 15 minutes
            assert False
        except RuntimeError as e:
            assert "never reached" in str(e), e
    finally:
        pipeline.run_cmd = orig


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
