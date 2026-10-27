"""The dashboard's channels: Lantern Tales (narrated Shorts) and Roommate Wars (stickman skits). A job names its channel
in channel.txt; a job without one is Lantern's, so every job made before the switch keeps working as it did."""
from dataclasses import dataclass
from pathlib import Path

import pipeline as p


@dataclass(frozen=True)
class Channel:
    key: str
    name: str
    kind: str  # "shorts" (Lantern's narrated pipeline) or "skit" (skit.py, skit_video.py)
    folder: Path  # its topics.txt, niche.txt and youtube_token.json
    id_env: str  # the .env name of its YouTube channel id, for analytics


CHANNELS = {"lantern": Channel("lantern", "Lantern Tales", "shorts", p.ROOT, "YOUTUBE_CHANNEL_ID"),
            "skits": Channel("skits", "Roommate Wars", "skit", p.ROOT / "channels" / "skits", "SKITS_CHANNEL_ID")}
DEFAULT = "lantern"


def get(key: str | None) -> Channel:
    """The channel with this key; Lantern Tales for anything unknown."""
    return CHANNELS.get((key or "").strip(), CHANNELS[DEFAULT])


def job_channel(job: Path) -> Channel:
    try:
        return get((job / "channel.txt").read_text(encoding="utf-8"))
    except OSError:
        return CHANNELS[DEFAULT]


def topics_file(ch: Channel) -> Path:
    return ch.folder / "topics.txt"


def niche_file(ch: Channel) -> Path:
    return ch.folder / "niche.txt"


def token_file(ch: Channel) -> Path:
    return ch.folder / "youtube_token.json"


def suggestions_file(ch: Channel) -> Path:
    """Gemini's daily ideas for the Analytics page, one cache per channel; Lantern keeps its old name."""
    return p.JOBS / (".suggestions.json" if ch.key == DEFAULT else f".suggestions-{ch.key}.json")
