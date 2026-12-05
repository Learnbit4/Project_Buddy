from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from buddy.core.errors import ExportError
from buddy.core.results import AnalysisResult
from buddy.core.schema import Session

_FONT_DIR = Path(__file__).parent / "fonts"
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _t(text: str | None) -> str:
    return _CONTROL.sub("", (text or "").replace("\u00a0", " "))


def _when(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return iso


def render_report(
    session: Session, result: AnalysisResult, *, include_transcript: bool = False, model: str | None = None
) -> bytes:
    """Summary, takeaways, action items table, open questions, optional transcript appendix."""
    try:
        from fpdf import FPDF
        from fpdf.enums import XPos, YPos
        from fpdf.fonts import FontFace
    except ImportError as exc:
        raise ExportError('PDF export needs fpdf2: python -m pip install -e ".[pdf]"') from exc

    regular, bold = _FONT_DIR / "DejaVuSans.ttf", _FONT_DIR / "DejaVuSans-Bold.ttf"
    if not (regular.is_file() and bold.is_file()):
        raise ExportError(f"Bundled fonts are missing from {_FONT_DIR}. Re-copy export/fonts/.")

    class _Report(FPDF):
        def footer(self) -> None:
            self.set_y(-14)
            self.set_font("DejaVu", "", 8)
            self.set_text_color(120)
            self.cell(0, 8, f"Page {self.page_no()} of {{nb}}", align="C")

    pdf = _Report(format="A4")
    pdf.add_font("DejaVu", "", str(regular))
    pdf.add_font("DejaVu", "B", str(bold))
    pdf.set_margins(16, 16, 16)
    pdf.set_auto_page_break(True, margin=18)
    pdf.set_title(_t(session.title))
    pdf.set_creator("Project Buddy")
    pdf.alias_nb_pages()
    pdf.add_page()

    def para(text: str, size: float = 10, style: str = "", gap: float = 1.5, indent: float = 0) -> None:
        pdf.set_font("DejaVu", style, size)
        pdf.set_text_color(30)
        pdf.set_x(pdf.l_margin + indent)
        pdf.multi_cell(0, size * 0.52, _t(text), align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(gap)

    def heading(text: str) -> None:
        pdf.ln(3)
        pdf.set_font("DejaVu", "B", 13)
        pdf.set_text_color(20, 60, 110)
        pdf.cell(0, 8, _t(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_draw_color(180)
        pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
        pdf.ln(2.5)

    pdf.set_font("DejaVu", "B", 18)
    pdf.set_text_color(15)
    pdf.multi_cell(0, 9, _t(session.title), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    kind = "Live meeting" if session.source_type == "live_meeting" else "Document"
    pdf.set_font("DejaVu", "", 9)
    pdf.set_text_color(110)
    n_seg = len(session.segments)
    plural = "" if n_seg == 1 else "s"
    how = ""
    if result.chunks:
        how = f"  ·  analyzed in {result.chunks} chunk{'' if result.chunks == 1 else 's'}" + (f" with {model}" if model else "")
    pdf.cell(0, 6, f"{kind}  ·  {_when(session.created_at)}  ·  {n_seg} segment{plural}{how}",
             new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    if result.warnings:
        heading("Warnings")
        for w in result.warnings:
            para(f"•  {w}", 9.5, indent=2)

    heading("Executive summary")
    para(result.executive_summary)

    if result.key_takeaways:
        heading("Key takeaways")
        for t in result.key_takeaways:
            para(f"•  {t}", indent=2)

    heading("Action items")
    if not result.action_items:
        para("None found.", style="")
    else:
        pdf.set_font("DejaVu", "", 9)
        pdf.set_text_color(30)
        with pdf.table(
            col_widths=(5, 40, 14, 17, 24),
            line_height=4.6,
            padding=1.2,
            headings_style=FontFace(emphasis="BOLD", fill_color=(228, 236, 246)),
        ) as table:
            head = table.row()
            for h in ("#", "Task", "Owner", "When / context", "Source"):
                head.cell(h)
            for n, it in enumerate(result.action_items, start=1):
                src = f"{it.timestamp or '?'}\n" + ("verified" if it.verified else "UNVERIFIED")
                row = table.row()
                for cell in (str(n), it.task, it.owner or "-", it.deadline_or_context or "-", src):
                    row.cell(_t(cell))
        if any(not it.verified for it in result.action_items):
            pdf.ln(1.5)
            para("UNVERIFIED: the supporting quote could not be found in the source text. "
                 "Check these items by hand.", 8.5, gap=0)

    if result.open_questions_or_risks:
        heading("Open questions and risks")
        for q in result.open_questions_or_risks:
            para(f"•  {q}", indent=2)

    if include_transcript:
        pdf.add_page()
        heading("Appendix: cleaned transcript" if session.source_type == "live_meeting" else "Appendix: source text")
        for seg in session.segments:
            para(f"[{seg.timestamp}] {seg.speaker_or_section}", 8.5, "B", gap=0.3)
            para(seg.text, 9, gap=2.5)

    return bytes(pdf.output())
