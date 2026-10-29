"""Plain-assert tests for stickman.py: run `.venv\\Scripts\\python test_stickman.py`."""
import numpy as np

from stickman import ACCESSORIES, ACTIONS, FACES, Character, Pose, snapshot

C = Character("Jake", "cap", (0.85, 0.28, 0.23))


def test_same_pose_same_pixels():
    a = snapshot(C, Pose(face="angry", action="jump", t=0.3, mouth=2))
    b = snapshot(C, Pose(face="angry", action="jump", t=0.3, mouth=2))
    assert a == b and len(a) == 400 * 800 * 4


def test_unknown_face_and_action_fall_back():
    assert snapshot(C, Pose(face="furious")) == snapshot(C, Pose())
    assert snapshot(C, Pose(action="moonwalk")) == snapshot(C, Pose())


def test_every_face_and_action_shows():
    base = snapshot(C, Pose())
    for f in FACES[1:]:
        assert snapshot(C, Pose(face=f)) != base, f
    for a in ACTIONS[1:]:
        assert snapshot(C, Pose(action=a, t=0.3)) != base, a


def test_every_action_draws_at_any_time_either_way():
    for a in ACTIONS:
        for t in (0, 0.3, 1.7):
            for facing in (1, -1):
                b = snapshot(C, Pose(action=a, t=t, facing=facing))
                alpha = np.frombuffer(b, np.uint8).reshape(800, 400, 4)[..., 3]
                assert (alpha > 0).sum() > 5000, (a, t, facing)
                assert not alpha[790:].any(), (a, t, facing)  # nothing sinks below the feet at y 760
                if a in ACTIONS[10:]:
                    assert b != snapshot(C, Pose(t=t, facing=facing)), (a, t, facing)


def dark_in_head(b: bytes) -> int:
    px = np.frombuffer(b, np.uint8).reshape(800, 400, 4)[40:270, 85:315]  # head box; ARGB32 is B, G, R, A in memory
    return int(((px[..., 3] > 200) & (px[..., 2] < 80)).sum())


def test_open_mouth_shows_more_dark():
    for f in FACES:
        assert dark_in_head(snapshot(C, Pose(face=f, mouth=2))) > dark_in_head(snapshot(C, Pose(face=f, mouth=0))), f


def test_blink_and_facing_change_pixels():
    base = snapshot(C, Pose())
    assert snapshot(C, Pose(blink=True)) != base
    assert snapshot(C, Pose(facing=-1)) != base


def test_wave_hand_clear_of_the_head():
    # through the whole swing the fist (radius 0.05) never touches the head (radius R, its outline half outside)
    from stickman import ARM, HEAD_Y, OUTLINE, R, SHOULDER, _angles
    for k in range(48):
        (up, lo), _ = _angles("wave", k / 48)[0]
        hx = ARM * (np.sin(np.radians(up)) + np.sin(np.radians(lo)))
        hy = SHOULDER + ARM * (np.cos(np.radians(up)) + np.cos(np.radians(lo)))
        assert np.hypot(hx, hy - HEAD_Y) > R * (1 + OUTLINE / 2) + 0.05, (k, hx, hy)


def test_accessories_differ():
    shots = [snapshot(Character("X", a, (0.2, 0.5, 0.85)), Pose()) for a in (*ACCESSORIES, "none")]
    assert len(set(shots)) == len(shots)


if __name__ == "__main__":
    tests = [f for name, f in list(globals().items()) if name.startswith("test_") and callable(f)]
    for t in tests:
        t()
    print(f"OK {len(tests)} tests")
