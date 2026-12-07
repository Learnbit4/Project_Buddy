import json

import docx
import pymupdf
import pytest
from fakes import FakeLLM, map_json, QUOTE

from buddy.core.cancel import CancelToken
from buddy.core.config import Settings
from buddy.core.errors import Cancelled, NoTextLayerError
from buddy.core.results import ActionItem, AnalysisResult
from buddy.core.schema import Segment, Session
from buddy.export.pdf_report import render_report
from buddy.interfaces import cli
from buddy.services.documents import analyze_document


def test_pdf_report_bytes_unicode_and_appendix():
    s = Session(source_type="document", title="Ünï ✓ 日本", segments=[Segment(timestamp="Page 1", speaker_or_section="A", text="Hello\x00 wörld " * 50)])
    r = AnalysisResult(executive_summary="Sum", key_takeaways=["a"], warnings=["w"],
                       action_items=[ActionItem(task="t " * 80, owner="Dana", timestamp="Page 1", verified=False)])
    plain = render_report(s, r)
    with_app = render_report(s, r, include_transcript=True)
    assert plain[:5] == b"%PDF-" and len(with_app) > len(plain)
    doc = pymupdf.open(stream=plain, filetype="pdf")
    text = "".join(p.get_text() for p in doc)
    assert "UNVERIFIED" in text and "Executive summary" in text


def cfg(tmp_path):
    return Settings(_env_file=None, data_dir=tmp_path / "data")


def write_docx(path):
    d = docx.Document()
    d.add_heading("Contracts", 1)
    d.add_paragraph(f"Meeting notes. {QUOTE}. Other text follows.")
    d.save(path)


def handler(kind, user, n):
    if kind == "map":
        return map_json(action_items=[{"task": "Send the signed contract", "owner": "Dana", "timestamp": "Section 1", "quote": QUOTE}])
    return json.dumps({"executive_summary": "S", "key_takeaways": ["T"]})


def test_analyze_document_end_to_end(tmp_path):
    src = tmp_path / "notes.docx"
    write_docx(src)
    llm = FakeLLM(handler)
    seen = []
    run = analyze_document(src, seen.append, cfg=cfg(tmp_path), llm=llm)
    d = tmp_path / "data" / "sessions" / run.session_id
    assert sorted(p.name for p in d.iterdir()) == ["meta.json", "report.pdf", "result.json", "transcript.jsonl"]
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    assert meta["status"] == "done" and meta["title"] == "notes"
    assert (d / "report.pdf").read_bytes()[:5] == b"%PDF-"
    assert run.result.action_items[0].verified and llm.unloaded
    assert [p.stage for p in seen][0] == "ingest" and seen[-1].stage == "export"


def test_scanned_pdf_creates_nothing_on_disk(tmp_path):
    p = tmp_path / "scan.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(p)
    c = cfg(tmp_path)
    with pytest.raises(NoTextLayerError):
        analyze_document(p, cfg=c, llm=FakeLLM())
    assert not (tmp_path / "data").exists()


def test_cancel_marks_session_cancelled(tmp_path):
    src = tmp_path / "n.md"
    src.write_text("# A\nhello world text here", encoding="utf-8")
    tok = CancelToken()
    tok.cancel()
    with pytest.raises(Cancelled):
        analyze_document(src, cancel=tok, cfg=cfg(tmp_path), llm=FakeLLM())
    meta = next((tmp_path / "data" / "sessions").iterdir()) / "meta.json"
    assert json.loads(meta.read_text(encoding="utf-8"))["status"] == "cancelled"


def test_cli_file_success_and_errors(tmp_path, monkeypatch, capsys):
    src = tmp_path / "n.md"
    src.write_text("# A\nhello", encoding="utf-8")
    real = cli.analyze_document
    monkeypatch.setattr(cli, "analyze_document", lambda p, prog, tok, **kw: real(p, prog, tok, cfg=cfg(tmp_path), llm=FakeLLM(handler), **kw))
    out = tmp_path / "out" / "r.pdf"
    assert cli.main(["--file", str(src), "--out", str(out)]) == 0
    assert out.read_bytes()[:5] == b"%PDF-" and "Action items" in capsys.readouterr().out
    assert cli.main(["--file", str(tmp_path / "nope.md")]) == 1
    assert "not found" in capsys.readouterr().err
    assert cli.main([]) == 2


def test_cli_list_devices_and_bleed(monkeypatch, capsys):
    from buddy.core.ports import AudioDevice
    from buddy.ingestion.live.bleed import BleedReport

    monkeypatch.setattr(cli, "list_devices", lambda: [AudioDevice(1, "Speakers [Loopback]", "loopback", 2, 48000, True),
                                                      AudioDevice(2, "Mic", "input", 1, 44100)])
    assert cli.main(["--list-devices"]) == 0
    out = capsys.readouterr().out
    assert "1* Speakers [Loopback]" in out and "Mic" in out
    monkeypatch.setattr(cli, "check_bleed", lambda *a, **k: BleedReport(-30, -60, 0.1, "ok", "fine"))
    assert cli.main(["--check-bleed"]) == 0
    assert "OK" in capsys.readouterr().out
    monkeypatch.setattr(cli, "check_bleed", lambda *a, **k: BleedReport(-30, -20, 0.8, "bleed", "leak"))
    assert cli.main(["--check-bleed"]) == 1


def test_cli_listen_writes_transcript_and_stops_on_ctrl_c(tmp_path, monkeypatch, capsys):
    import threading
    from fakes_audio import FakeAudio, FakeSTT, chunked, noise, silence
    from buddy.services.meeting import MeetingSession

    audio = FakeAudio(chunked("remote", silence(1) + noise(2) + silence(1.2), 0.0))
    monkeypatch.setattr(cli, "load_settings", lambda: cfg(tmp_path))
    monkeypatch.setattr(cli, "MeetingSession", lambda c, title=None: MeetingSession(c, title=title, audio=audio, stt=FakeSTT()))
    handlers = []
    monkeypatch.setattr(cli.signal, "signal", lambda sig, h: handlers.append(h))
    threading.Timer(1.0, lambda: handlers[0](2, None)).start()
    assert cli.main(["--listen", "--yes", "--title", "T"]) == 0
    out = capsys.readouterr().out
    assert "Remote: words from remote" in out and "Transcript:" in out
    sessions = list((tmp_path / "data" / "sessions").iterdir())
    assert len(sessions) == 1 and (sessions[0] / "transcript.jsonl").read_text(encoding="utf-8").count("\n") == 1


def test_cli_shows_elapsed_seconds_during_a_slow_step(tmp_path, capsys):
    import time
    from pathlib import Path
    from types import SimpleNamespace

    from buddy.core.events import Progress

    def job(show, token):
        show(Progress("map", 1, 4, "00:01:00 to 00:02:00"))
        time.sleep(2.3)  # a slow Gemini call
        return SimpleNamespace(report_path=Path(tmp_path / "r.pdf"), result=AnalysisResult(executive_summary="s"))

    (tmp_path / "r.pdf").write_bytes(b"%PDF-")
    assert cli._run_job(job, None) == 0
    out = capsys.readouterr().out
    assert "Analyzing 1/4" in out and "(1s)" in out and "(2s)" in out


def test_cli_reports_a_bad_env_value_as_a_message(monkeypatch, capsys):
    monkeypatch.setenv("BUDDY_LOOPBACK_DEVICE_ID", "speakers")
    assert cli.main(["--sessions"]) == 1
    err = capsys.readouterr().err
    assert "BUDDY_LOOPBACK_DEVICE_ID" in err and "Traceback" not in err
