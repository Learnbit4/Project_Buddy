from __future__ import annotations

from pathlib import Path

from buddy.core.errors import IngestionError
from buddy.core.schema import Session
from buddy.ingestion.documents.common import build_session
from buddy.ingestion.documents.docx_loader import load_docx
from buddy.ingestion.documents.pdf_loader import load_pdf
from buddy.ingestion.documents.text_loader import load_md, load_txt

_LOADERS = {".pdf": load_pdf, ".docx": load_docx, ".md": load_md, ".txt": load_txt}
SUPPORTED_SUFFIXES = tuple(_LOADERS)


def load_document(path: Path | str) -> Session:
    """Read a .pdf/.docx/.md/.txt into a Session, keeping page numbers and section headers."""
    path = Path(path)
    if not path.is_file():
        raise IngestionError(f"File not found: {path}")
    suffix = path.suffix.lower()
    loader = _LOADERS.get(suffix)
    if loader is None:
        hint = " Convert .doc to .docx first." if suffix == ".doc" else ""
        raise IngestionError(
            f"Unsupported file type {suffix or '(none)'}. Supported: {', '.join(SUPPORTED_SUFFIXES)}.{hint}"
        )
    return build_session(path, loader(path))
