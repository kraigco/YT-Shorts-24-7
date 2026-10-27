"""Round-head stickmen for the Roommate Wars skits, drawn in code so each character looks the same in every frame.
Interface pinned first (docs/superpowers/plans/2026-10-27-roommate-wars.md, Task 2); the drawing comes with Task 2."""
from dataclasses import dataclass

FACES = ("neutral", "angry", "shocked", "laughing", "smug", "scared")
ACTIONS = ("none", "walk_in", "walk_out", "point", "facepalm", "shrug", "hands_up", "jump", "fall", "shake")
ACCESSORIES = ("cap", "glasses", "ponytail", "mustache")


@dataclass(frozen=True)
class Character:
    name: str
    accessory: str  # one of ACCESSORIES; anything else draws no accessory
    color: tuple[float, float, float]  # 0-1 RGB: accessory and caption color


@dataclass(frozen=True)
class Pose:
    face: str = "neutral"
    action: str = "none"
    t: float = 0.0  # seconds into the action: walk cycle, jump arc, fall
    mouth: int = 0  # 0 closed, 1 half, 2 open
    blink: bool = False
    facing: int = 1  # 1 faces right, -1 faces left
