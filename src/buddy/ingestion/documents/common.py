from __future__ import annotations

from pathlib import Path

from buddy.core.errors import IngestionError
from buddy.core.schema import Segment, Session

MAX_SEGMENT_CHARS = 3000
MAX_SECTION_CHARS = 120


def clip(text: str, limit: int = MAX_SECTION_CHARS) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


class SegmentBuilder:
    """Accumulates paragraphs under a (timestamp, section) label and emits Segments.

    Flushes when the label changes or the buffer passes `max_chars`, so no segment is huge.
    With `auto_label`, the timestamp becomes "<label> N" and N advances on every flush.
    """

    def __init__(self, *, max_chars: int = MAX_SEGMENT_CHARS, auto_label: str | None = None):
        self.segments: list[Segment] = []
        self.section = "Document"
        self._auto = auto_label
        self._count = 1
        self.timestamp = f"{auto_label} 1" if auto_label else "Section 1"
        self._max = max_chars
        self._buf: list[str] = []
        self._len = 0

    def add(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        if self._len and self._len + len(text) > self._max:
            self.flush()
        self._buf.append(text)
        self._len += len(text)

    def flush(self) -> None:
        if not self._buf:
            return
        self.segments.append(
            Segment(timestamp=self.timestamp, speaker_or_section=self.section, text="\n\n".join(self._buf))
        )
        self._buf, self._len = [], 0
        if self._auto:
            self._count += 1
            self.timestamp = f"{self._auto} {self._count}"

    def move_to(self, timestamp: str, section: str) -> None:
        self.flush()
        self.timestamp = timestamp
        self.section = section

    @property
    def has_pending(self) -> bool:
        return bool(self._buf)


def build_session(path: Path, segments: list[Segment]) -> Session:
    segments = [s for s in segments if s.text.strip()]
    if not segments:
        raise IngestionError(f"{path.name} contains no text.")
    return Session(source_type="document", title=path.stem, segments=segments)
