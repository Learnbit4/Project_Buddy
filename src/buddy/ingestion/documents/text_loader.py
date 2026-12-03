from __future__ import annotations

import re
from pathlib import Path

from buddy.core.errors import IngestionError
from buddy.core.schema import Segment
from buddy.ingestion.documents.common import SegmentBuilder, clip

_MD_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^\s{0,3}(```|~~~)")


def _read_utf8(path: Path) -> str:
    try:
        return path.read_bytes().decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as exc:
        raise IngestionError(f"{path.name} is not valid UTF-8. Re-save it as UTF-8 and retry.") from exc


def load_txt(path: Path) -> list[Segment]:
    builder = SegmentBuilder(auto_label="Part")
    for para in re.split(r"\n\s*\n", _read_utf8(path)):
        builder.add(para)
    builder.flush()
    return builder.segments


def load_md(path: Path) -> list[Segment]:
    builder = SegmentBuilder()
    section_no = 1
    para: list[str] = []
    seen_content = False  # content since the last heading

    def end_para() -> None:
        nonlocal seen_content
        if para:
            builder.add("\n".join(para))
            seen_content = True
            para.clear()

    in_fence = False
    for line in _read_utf8(path).split("\n"):
        if _FENCE.match(line):
            in_fence = not in_fence
            para.append(line)
            continue
        m = None if in_fence else _MD_HEADING.match(line)
        if m:
            end_para()
            if seen_content:
                section_no += 1
            seen_content = False
            builder.move_to(f"Section {section_no}", clip(m.group(2)))
        elif not in_fence and not line.strip():
            end_para()
        else:
            para.append(line)
    end_para()
    builder.flush()
    return builder.segments
