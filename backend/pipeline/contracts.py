from pathlib import Path
from typing import Protocol, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Highlight:
    start_seconds: float
    end_seconds: float
    reason: str


class ClipDiscovery(Protocol):
    def discover(self, streamer_id: str) -> Sequence[str]: ...


class HighlightAnalysis(Protocol):
    def analyze(self, media: Path) -> Sequence[Highlight]: ...


class Transcription(Protocol):
    def transcribe(self, media: Path) -> str: ...


class CommentaryGeneration(Protocol):
    """Must create substantive original analysis, with human review before publication."""
    def generate(self, transcript: str, context: str) -> str: ...


class VideoProcessing(Protocol):
    def render(self, media: Path, highlight: Highlight, commentary: str, output: Path) -> Path: ...


class Publishing(Protocol):
    """Future implementations must recheck rights and emergency state immediately before dispatch."""
    def publish(self, approved_video_id: str, account_id: str, idempotency_key: str) -> str: ...


class Analytics(Protocol):
    def snapshot(self, published_post_id: str) -> dict[str, int]: ...
