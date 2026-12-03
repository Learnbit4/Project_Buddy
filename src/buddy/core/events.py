from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Union

from buddy.core.schema import Segment


@dataclass(frozen=True)
class SegmentAdded:
    segment: Segment


@dataclass(frozen=True)
class Progress:
    stage: str
    done: int
    total: int
    message: str = ""


@dataclass(frozen=True)
class Done:
    session_id: str
    report_path: str | None = None


@dataclass(frozen=True)
class Failed:
    error: str


SessionEvent = Union[SegmentAdded, Progress, Done, Failed]
EventCallback = Callable[[SessionEvent], None]
ProgressCallback = Callable[[Progress], None]
