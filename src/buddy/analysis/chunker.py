from __future__ import annotations

import math
import re
from dataclasses import dataclass

from buddy.core.schema import Segment, Session

CHARS_PER_TOKEN = 3.5  # conservative: real tokenizers differ, and local Qwen runs denser than GPT-style


def estimate_tokens(text: str) -> int:
    return max(1, math.ceil(len(text) / CHARS_PER_TOKEN))


def render_segment(seg: Segment) -> str:
    return f"[{seg.timestamp}] {seg.speaker_or_section}: {seg.text}"


@dataclass(frozen=True)
class Chunk:
    index: int
    segments: tuple[Segment, ...]
    text: str
    tokens: int

    @property
    def start_label(self) -> str:
        return self.segments[0].timestamp

    @property
    def end_label(self) -> str:
        return self.segments[-1].timestamp


def _hard_split(text: str, max_chars: int) -> list[str]:
    parts: list[str] = []
    current = ""
    for word in text.split():
        while len(word) > max_chars:  # a "word" longer than a chunk (URLs, base64)
            if current:
                parts.append(current)
                current = ""
            parts.append(word[:max_chars])
            word = word[max_chars:]
        if current and len(current) + 1 + len(word) > max_chars:
            parts.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        parts.append(current)
    return parts


def _split_text(text: str, max_chars: int) -> list[str]:
    """Split at paragraph boundaries, then sentences, then words."""
    atoms: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        if len(para) <= max_chars:
            atoms.append(para)
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", para):
            atoms.extend(_hard_split(sentence, max_chars) if len(sentence) > max_chars else [sentence])
    pieces: list[str] = []
    current = ""
    for atom in atoms:
        if current and len(current) + 2 + len(atom) > max_chars:
            pieces.append(current)
            current = atom
        else:
            current = f"{current}\n\n{atom}" if current else atom
    if current:
        pieces.append(current)
    return pieces


def _units(session: Session, max_piece_tokens: int) -> list[tuple[Segment, int]]:
    units: list[tuple[Segment, int]] = []
    for seg in session.segments:
        tokens = estimate_tokens(render_segment(seg))
        if tokens <= max_piece_tokens:
            units.append((seg, tokens))
            continue
        label = len(render_segment(seg.model_copy(update={"text": ""})))
        max_chars = max(100, int(max_piece_tokens * CHARS_PER_TOKEN) - label)
        for piece in _split_text(seg.text, max_chars):
            part = seg.model_copy(update={"text": piece})
            units.append((part, estimate_tokens(render_segment(part))))
    return units


def chunk_session(session: Session, target_tokens: int = 2200, overlap_tokens: int = 200) -> list[Chunk]:
    """Greedy packing at segment boundaries; the tail of each chunk is repeated in the next."""
    if overlap_tokens >= target_tokens:
        raise ValueError("overlap_tokens must be smaller than target_tokens")
    # Pieces are at most half a chunk, so every chunk holds >= 2 pieces and overlap can work.
    units = _units(session, max(100, target_tokens // 2))

    chunks: list[Chunk] = []
    current: list[tuple[Segment, int]] = []
    current_tokens = 0

    def emit() -> None:
        segs = tuple(s for s, _ in current)
        text = "\n".join(render_segment(s) for s in segs)
        chunks.append(Chunk(len(chunks), segs, text, current_tokens))

    for unit in units:
        if current and current_tokens + unit[1] > target_tokens:
            emit()
            tail: list[tuple[Segment, int]] = []
            tail_tokens = 0
            for prev in reversed(current):
                if tail_tokens + prev[1] > overlap_tokens:
                    break
                tail.insert(0, prev)
                tail_tokens += prev[1]
            current, current_tokens = tail, tail_tokens
        current.append(unit)
        current_tokens += unit[1]
    if current:
        emit()
    return chunks
