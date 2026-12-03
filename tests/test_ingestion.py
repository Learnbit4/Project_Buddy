import docx
import pymupdf
import pytest

from buddy.core.errors import IngestionError, NoTextLayerError
from buddy.ingestion.documents import load_document


def test_markdown_sections_and_fences(tmp_path):
    p = tmp_path / "n.md"
    p.write_text("# Intro\nHello there.\n\n```\n# not a heading\n```\n\n## Plan\nDo the thing.\n", encoding="utf-8")
    s = load_document(p)
    assert s.title == "n" and s.source_type == "document"
    assert [x.speaker_or_section for x in s.segments] == ["Intro", "Plan"]
    assert [x.timestamp for x in s.segments] == ["Section 1", "Section 2"]
    assert "# not a heading" in s.segments[0].text


def test_txt_parts_and_bom(tmp_path):
    p = tmp_path / "a.txt"
    p.write_bytes("\ufeffone\n\ntwo".encode("utf-8"))
    s = load_document(p)
    assert s.segments[0].text == "one\n\ntwo" and s.segments[0].timestamp == "Part 1"


def test_non_utf8_fails_clearly(tmp_path):
    p = tmp_path / "a.txt"
    p.write_bytes("café".encode("latin-1"))
    with pytest.raises(IngestionError, match="UTF-8"):
        load_document(p)


def test_empty_and_unsupported(tmp_path):
    (tmp_path / "e.txt").write_text("  \n", encoding="utf-8")
    with pytest.raises(IngestionError, match="no text"):
        load_document(tmp_path / "e.txt")
    (tmp_path / "x.doc").write_bytes(b"x")
    with pytest.raises(IngestionError, match="Convert .doc"):
        load_document(tmp_path / "x.doc")
    with pytest.raises(IngestionError, match="not found"):
        load_document(tmp_path / "missing.md")


def test_docx_headings_and_tables(tmp_path):
    d = docx.Document()
    d.add_heading("Budget", 1)
    d.add_paragraph("We spend money.")
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text, t.rows[0].cells[1].text = "Item", "Cost"
    d.add_heading("Risks", 1)
    d.add_paragraph("Inflation.")
    p = tmp_path / "b.docx"
    d.save(p)
    s = load_document(p)
    assert [x.speaker_or_section for x in s.segments] == ["Budget", "Risks"]
    assert "Item | Cost" in s.segments[0].text and s.segments[1].timestamp == "Section 2"


def _make_pdf(path, pages, with_text=True):
    doc = pymupdf.open()
    for i, body in enumerate(pages, start=1):
        page = doc.new_page()
        if with_text:
            page.insert_text((72, 80), f"Chapter {i}", fontsize=20)
            y = 120
            for line in body:
                page.insert_text((72, y), line, fontsize=11)
                y += 16
            page.insert_text((290, 800), str(i), fontsize=9)  # page number, must be stripped
    doc.save(path)
    doc.close()


def test_pdf_pages_and_headings(tmp_path):
    p = tmp_path / "r.pdf"
    _make_pdf(p, [["Alpha beta gamma delta epsilon."] * 3, ["Second page body text goes here."] * 3,
                  ["Third page body text goes here."] * 3])
    s = load_document(p)
    assert [x.timestamp for x in s.segments] == ["Page 1", "Page 2", "Page 3"]
    assert s.segments[1].speaker_or_section == "Chapter 2"
    assert "Second page" in s.segments[1].text
    assert all(x.text.strip() != str(i) for i, x in enumerate(s.segments, 1))


def test_scanned_pdf_fails_with_clear_message(tmp_path):
    p = tmp_path / "scan.pdf"
    _make_pdf(p, [[], []], with_text=False)
    with pytest.raises(NoTextLayerError, match="OCR is not supported"):
        load_document(p)


def test_corrupt_pdf(tmp_path):
    p = tmp_path / "bad.pdf"
    p.write_bytes(b"not a pdf at all")
    with pytest.raises(IngestionError):
        load_document(p)
