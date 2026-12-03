from __future__ import annotations

import logging
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from buddy.core.errors import IngestionError, NoTextLayerError
from buddy.core.schema import Segment
from buddy.ingestion.documents.common import SegmentBuilder, clip

log = logging.getLogger(__name__)

_MIN_CHARS_PER_PAGE = 20  # below this average the PDF is treated as scanned
_BOLD_FLAG = 16
_PAGE_NUMBER = re.compile(r"^(page\s*)?\d+(\s*(/|of)\s*\d+)?$")


@dataclass
class _Block:
    page: int
    text: str
    size: float
    bold: bool
    lines: int


def _join_lines(lines: list[str]) -> str:
    out = ""
    for line in (ln.strip() for ln in lines):
        if not line:
            continue
        if out.endswith("-") and line[:1].islower():
            out = out[:-1] + line  # de-hyphenate a wrapped word
        else:
            out = f"{out} {line}" if out else line
    return out


def _page_blocks(page, page_no: int) -> list[_Block]:
    blocks: list[_Block] = []
    for raw in page.get_text("dict")["blocks"]:
        if raw.get("type") != 0:  # 0 = text, 1 = image
            continue
        texts: list[str] = []
        weighted = 0.0
        chars = 0
        bold = True
        for line in raw["lines"]:
            spans = [s for s in line["spans"] if s["text"].strip()]
            if not spans:
                continue
            texts.append("".join(s["text"] for s in line["spans"]))
            for s in spans:
                n = len(s["text"].strip())
                weighted += s["size"] * n
                chars += n
                bold = bold and (bool(s["flags"] & _BOLD_FLAG) or "bold" in s["font"].lower())
        text = _join_lines(texts)
        if text and chars:
            blocks.append(_Block(page_no, text, round(weighted / chars * 2) / 2, bold, len(texts)))
    return blocks


def _is_heading(b: _Block, body_size: float) -> bool:
    if len(b.text) > 150 or b.lines > 3:
        return False
    if b.size >= body_size * 1.15:
        return True
    return (
        b.bold
        and b.size >= body_size * 0.95
        and len(b.text) <= 80
        and not b.text.rstrip().endswith((".", ",", ";"))
    )


def _drop_repeated(blocks: list[_Block], page_count: int) -> list[_Block]:
    """Remove running headers/footers and page numbers (short blocks repeating across pages)."""
    if page_count < 3:
        return blocks

    def key(b: _Block) -> str:
        text = b.text.lower().strip()
        # Only page-number-like text is digit-normalised; "Chapter 2" must stay distinct from "Chapter 3".
        return re.sub(r"\d+", "#", text) if _PAGE_NUMBER.match(text) else text

    pages: dict[str, set[int]] = {}
    for b in blocks:
        if len(b.text) <= 80:
            pages.setdefault(key(b), set()).add(b.page)
    limit = max(3, math.ceil(0.4 * page_count))
    return [b for b in blocks if not (len(b.text) <= 80 and len(pages[key(b)]) >= limit)]


def _build(blocks: list[_Block], body_size: float, use_headings: bool) -> list[Segment]:
    builder = SegmentBuilder()
    current_page = None
    for b in blocks:
        if b.page != current_page:
            current_page = b.page
            builder.move_to(f"Page {b.page}", builder.section)
        if use_headings and _is_heading(b, body_size):
            builder.move_to(f"Page {b.page}", clip(b.text))
        else:
            builder.add(b.text)
    builder.flush()
    return builder.segments


def load_pdf(path: Path) -> list[Segment]:
    try:
        import pymupdf
    except ImportError as exc:
        raise IngestionError('PDF support needs PyMuPDF: python -m pip install -e ".[docs]"') from exc
    try:
        doc = pymupdf.open(str(path))
    except Exception as exc:  # noqa: BLE001
        raise IngestionError(f"Cannot open {path.name} as a PDF: {exc}") from exc

    with doc:
        if doc.needs_pass:
            raise IngestionError(f"{path.name} is password-protected. Remove the password and retry.")
        page_count = doc.page_count
        blocks: list[_Block] = []
        empty_pages = 0
        for i, page in enumerate(doc, start=1):
            page_blocks = _page_blocks(page, i)
            if not page_blocks:
                empty_pages += 1
            blocks.extend(page_blocks)

    total_chars = sum(len(b.text) for b in blocks)
    if page_count == 0 or total_chars < _MIN_CHARS_PER_PAGE * page_count:
        raise NoTextLayerError(
            f"{path.name} has no extractable text layer (it looks like a scanned or image-only PDF). "
            "OCR is not supported: use a text-based PDF, or run OCR on it first."
        )
    if empty_pages:
        log.warning("%s: %d of %d pages have no text and were skipped", path.name, empty_pages, page_count)

    blocks = _drop_repeated(blocks, page_count)
    sizes: Counter[float] = Counter()
    for b in blocks:
        sizes[b.size] += len(b.text)
    body_size = sizes.most_common(1)[0][0] if sizes else 0.0

    segments = _build(blocks, body_size, use_headings=True)
    return segments or _build(blocks, body_size, use_headings=False)
