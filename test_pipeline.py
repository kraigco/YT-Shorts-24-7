import json, os
from datetime import date
from pathlib import Path

from pipeline import *


def test_slugify():
    assert slugify("Who, or What, Lives Here?") == "who-or-what-lives-here"
    assert slugify("!!!") == "untitled"
    s = slugify("a" * 100)
    assert len(s) <= 40 and not s.endswith("-")


def test_job_status():
    import tempfile, pipeline
    with tempfile.TemporaryDirectory() as d:
        pipeline.JOBS = Path(d)
        j1 = new_job("The Lost Ship", date(2026, 10, 23))
        j2 = new_job("The Lost Ship", date(2026, 10, 23))
        assert j1.name == "2026-10-23-the-lost-ship" and j2.name.endswith("-2")
        assert get_status(j1) == "drafted"
        set_status(j1, "script_ok"); assert get_status(j1) == "script_ok"
        try: set_status(j1, "bogus"); assert False
        except ValueError: pass


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
