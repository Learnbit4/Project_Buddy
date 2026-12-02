from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Segment(BaseModel):
    timestamp: str  # "00:01:15" or "Page 2"
    speaker_or_section: str  # "Remote" | "You" | section header
    text: str


class Session(BaseModel):
    """Unified intermediate schema: every ingestion path produces this."""

    session_id: str = Field(default_factory=lambda: str(uuid4()))
    source_type: Literal["document", "live_meeting"]
    title: str
    created_at: str = Field(default_factory=_now)
    segments: list[Segment] = Field(default_factory=list)
