from __future__ import annotations

import re

from buddy.core.schema import Session

_MIN_LOOP_WORDS = 6  # a loop must cover at least this many words
_LOOP_SHARE = 0.4  # ...and at least this share of the segment


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def loop_share(text: str) -> float:
    """Share of a segment's words inside a phrase repeated back to back.

    'set it, set it, set it' and 'What is the name of the man?' said three times are the classic way
    Whisper fills audio it cannot understand. A loop is a stretch where each word equals the word one
    period earlier for 2.5+ repeats of the period (shifted starts like 'It's a good one. I'm a good one.
    I'm a good one.' count). A single word must repeat 5 times.
    """
    words = _words(text)
    covered = [False] * len(words)
    for n in range(1, 9):
        need = 5.0 if n == 1 else 2.5
        j = 0
        while j + n < len(words):
            if words[j] != words[j + n]:
                j += 1
                continue
            end = j
            while end + n < len(words) and words[end] == words[end + n]:
                end += 1
            span = end - j + n  # words from the first copy to the last matching word
            if span / n >= need:
                for k in range(j, j + span):
                    covered[k] = True
            j = end + 1
    return sum(covered) / len(words) if words else 0.0


def transcript_warnings(session: Session) -> list[str]:
    """Plain-language warnings when a live transcript looks like the speech model was guessing."""
    if session.source_type != "live_meeting":
        return []
    segs = session.segments
    looping = [
        s for s in segs
        if len(_words(s.text)) >= _MIN_LOOP_WORDS and loop_share(s.text) >= _LOOP_SHARE
        and loop_share(s.text) * len(_words(s.text)) >= _MIN_LOOP_WORDS
    ]
    if len(looping) >= 2 and len(looping) / len(segs) >= 0.2:
        return [
            f"{len(looping)} of {len(segs)} transcript segments contain repeated phrases, a typical sign that the "
            "speech model was guessing on unclear audio. The transcript and everything below may be unreliable."
        ]
    return []
