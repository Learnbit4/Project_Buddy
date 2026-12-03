from __future__ import annotations

from pathlib import Path

from buddy.core.errors import IngestionError
from buddy.core.schema import Segment
from buddy.ingestion.documents.common import SegmentBuilder, clip


def _table_text(table) -> str:
    rows: list[str] = []
    for row in table.rows:
        cells: list[str] = []
        for cell in row.cells:
            text = " ".join(cell.text.split())
            if text and (not cells or cells[-1] != text):  # merged cells repeat their text
                cells.append(text)
        if cells:
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def load_docx(path: Path) -> list[Segment]:
    try:
        import docx
        from docx.table import Table
    except ImportError as exc:
        raise IngestionError('DOCX support needs python-docx: python -m pip install -e ".[docs]"') from exc
    try:
        document = docx.Document(str(path))
    except Exception as exc:  # noqa: BLE001 - corrupt/encrypted/not a docx
        raise IngestionError(f"Cannot open {path.name} as .docx: {exc}") from exc

    builder = SegmentBuilder()
    section_no = 1
    seen_content = False
    for block in document.iter_inner_content():
        if isinstance(block, Table):
            builder.add(_table_text(block))
            seen_content = True
            continue
        text = block.text.strip()
        if not text:
            continue
        style = (block.style.name if block.style is not None else "") or ""
        if style == "Title" or style.lower().startswith("heading"):
            if seen_content:
                section_no += 1
            seen_content = False
            builder.move_to(f"Section {section_no}", clip(text))
        else:
            builder.add(text)
            seen_content = True
    builder.flush()
    return builder.segments
