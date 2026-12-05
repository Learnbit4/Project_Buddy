from __future__ import annotations

import re

from rapidfuzz import fuzz

from buddy.analysis.merge import content_tokens, timestamp_key
from buddy.analysis.verify import FIRST_PERSON
from buddy.core.schema import Segment, Session

WINDOW_S = 10.0  # only remote lines this close in time can be the source of a mic line
MIN_CONTENT_WORDS = 6  # short lines ("Okay.", "Power and budget.") are never dropped
COVERAGE = 0.6  # share of the mic line's content words that the nearby remote speech also contains
SEQUENCE = 80.0  # AND the mic line must match the remote speech in order (character alignment, 0-100)
SPEAKER_MIC, SPEAKER_REMOTE = "You", "Remote"
# Tuned on ONE real call (echoes scored 81-97, genuine speech 0). Re-tune after more real calls.


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def drop_echo(session: Session) -> tuple[Session, list[Segment]]:
    """Remove mic lines that are (degraded) copies of what the remote side just said.

    When the mic hears the speakers, the same words are transcribed twice: clean from the loopback,
    degraded from the mic. Keep the loopback copy. A line is dropped only if it passes BOTH a word-overlap
    and an in-order similarity test against remote speech within WINDOW_S seconds, and never if it is a
    first-person commitment ("I'll ..."): losing a task is worse than keeping a duplicate.
    transcript.jsonl is never modified; the dropped lines are reported.
    """
    if session.source_type != "live_meeting":
        return session, []
    remote = sorted((timestamp_key(s.timestamp), s.text) for s in session.segments
                    if s.speaker_or_section == SPEAKER_REMOTE)
    kept: list[Segment] = []
    dropped: list[Segment] = []
    for seg in session.segments:
        if seg.speaker_or_section == SPEAKER_MIC and not FIRST_PERSON.search(seg.text):
            tokens = content_tokens(seg.text)
            if len(tokens) >= MIN_CONTENT_WORDS:
                t = timestamp_key(seg.timestamp)
                near = [text for rt, text in remote if abs(rt - t) <= WINDOW_S]
                if near:
                    window = set().union(*(content_tokens(x) for x in near))
                    mine, theirs = _norm(seg.text), _norm(" ".join(near))
                    if (len(tokens & window) / len(tokens) >= COVERAGE and len(theirs) >= len(mine)
                            and fuzz.partial_ratio(mine, theirs) >= SEQUENCE):
                        dropped.append(seg)
                        continue
        kept.append(seg)
    return session.model_copy(update={"segments": kept}), dropped


def echo_warning(dropped: list[Segment]) -> str | None:
    if not dropped:
        return None
    examples = "; ".join(f"[{s.timestamp}] \u201c{s.text[:60]}\u201d" for s in dropped[:3])
    return (f"{len(dropped)} microphone line(s) were removed because they repeat what the remote side said "
            f"(the mic is probably hearing your speakers). First: {examples}. "
            "The saved transcript.jsonl is unchanged.")
