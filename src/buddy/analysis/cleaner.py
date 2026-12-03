from __future__ import annotations

import re

from buddy.core.schema import Segment, Session

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_FILLER = re.compile(r"(?:,\s*)?\b(?:um+|uh+|erm+|hmm+)\b(?:\s*,)?", re.IGNORECASE)


def _tidy_document(text: str) -> str:
    """Whitespace only: document text is never reworded, so quotes stay verbatim."""
    text = _CONTROL.sub("", text)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _tidy_speech(text: str) -> str:
    text = _CONTROL.sub("", text)
    text = _FILLER.sub(" ", text)
    text = " ".join(text.split())
    return re.sub(r"\s+([,.;:!?])", r"\1", text).strip(" ,")


def clean_session(session: Session, *, max_merged_chars: int = 1500) -> Session:
    """Pre-clean before analysis. Live meetings: strip fillers, merge same-speaker runs."""
    live = session.source_type == "live_meeting"
    out: list[Segment] = []
    for seg in session.segments:
        text = _tidy_speech(seg.text) if live else _tidy_document(seg.text)
        if not text:
            continue
        prev = out[-1] if out else None
        if (
            live
            and prev is not None
            and prev.speaker_or_section == seg.speaker_or_section
            and len(prev.text) + 1 + len(text) <= max_merged_chars
        ):
            out[-1] = prev.model_copy(update={"text": f"{prev.text} {text}"})
        else:
            out.append(seg.model_copy(update={"text": text}))
    return session.model_copy(update={"segments": out})
