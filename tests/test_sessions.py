import json

import pymupdf
import pytest
from fakes import QUOTE, REDUCE_JSON, FakeLLM, map_json, provider_error

from buddy.core.config import Settings
from buddy.core.errors import AnalysisError, ProviderError
from buddy.core.schema import Segment, Session
from buddy.interfaces import cli
from buddy.services.sessions import analyze_session, list_sessions, resolve_session_id
from buddy.services.store import SessionStore


def cfg(tmp_path):
    return Settings(_env_file=None, data_dir=tmp_path / "data")


def make_meeting(tmp_path, segments, title="Weekly sync", status="stopped"):
    store = SessionStore(tmp_path / "data")
    s = Session(source_type="live_meeting", title=title, segments=segments)
    store.create(s, status=status)
    return store, s


SEGS = [
    Segment(timestamp="00:00:30", speaker_or_section="Remote", text=f"Okay. {QUOTE}. Thanks everyone."),
    Segment(timestamp="00:00:10", speaker_or_section="You", text="Let us get started with the contract."),
    Segment(timestamp="00:01:05", speaker_or_section="Remote", text="Anything else before we close?"),
]


def handler(kind, user, n):
    if kind == "map":
        return map_json(action_items=[{"task": "Send the signed contract to legal", "owner": "Dana",
                                       "timestamp": "00:00:30", "quote": QUOTE}])
    return REDUCE_JSON


def test_analyze_session_sorts_by_time_writes_report_and_marks_done(tmp_path):
    store, s = make_meeting(tmp_path, SEGS)
    llm = FakeLLM(handler)
    run = analyze_session("latest", cfg=cfg(tmp_path), llm=llm)
    d = store.session_dir(s.session_id)
    assert run.session_id == s.session_id and run.result.action_items[0].verified
    assert run.result.action_items[0].timestamp == "00:00:30"
    first_prompt = llm.calls[0][1]
    assert first_prompt.index("[00:00:10]") < first_prompt.index("[00:00:30]") < first_prompt.index("Anything else")
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    assert meta["status"] == "done" and meta["analysis_error"] is None and (d / "result.json").exists()
    text = "".join(p.get_text() for p in pymupdf.open(d / "report.pdf"))
    assert "Appendix: cleaned transcript" in text and "A chunk summary." in text
    assert llm.unloaded


def test_appendix_is_optional(tmp_path):
    make_meeting(tmp_path, SEGS)
    run = analyze_session("latest", cfg=cfg(tmp_path), llm=FakeLLM(handler), include_transcript=False)
    assert "Appendix" not in "".join(p.get_text() for p in pymupdf.open(run.report_path))


def test_failed_analysis_keeps_the_transcript_status(tmp_path):
    store, s = make_meeting(tmp_path, SEGS)
    with pytest.raises(ProviderError):
        analyze_session("latest", cfg=cfg(tmp_path), llm=FakeLLM(lambda k, u, n: provider_error()))
    meta = json.loads((store.session_dir(s.session_id) / "meta.json").read_text(encoding="utf-8"))
    assert meta["status"] == "stopped" and "503" in meta["analysis_error"]
    analyze_session("latest", cfg=cfg(tmp_path), llm=FakeLLM(handler))  # retry works and clears the error
    meta = json.loads((store.session_dir(s.session_id) / "meta.json").read_text(encoding="utf-8"))
    assert meta["status"] == "done" and meta["analysis_error"] is None


def test_empty_transcript_and_unknown_session(tmp_path):
    make_meeting(tmp_path, [])
    with pytest.raises(AnalysisError, match="no transcribed speech"):
        analyze_session("latest", cfg=cfg(tmp_path), llm=FakeLLM())
    with pytest.raises(AnalysisError, match="No session matches"):
        analyze_session("zzzz", cfg=cfg(tmp_path), llm=FakeLLM())
    with pytest.raises(AnalysisError, match="no saved sessions"):
        analyze_session("latest", cfg=Settings(_env_file=None, data_dir=tmp_path / "empty"), llm=FakeLLM())


def test_resolve_by_prefix_and_ambiguity(tmp_path):
    store, a = make_meeting(tmp_path, SEGS, "A")
    _, b = make_meeting(tmp_path, SEGS, "B")
    assert resolve_session_id(store, a.session_id[:12]) == a.session_id
    assert resolve_session_id(store, "latest") in (a.session_id, b.session_id)
    with pytest.raises(AnalysisError, match="matches 2"):
        resolve_session_id(store, "")  # empty prefix matches everything


def test_half_written_last_line_is_skipped(tmp_path):
    store, s = make_meeting(tmp_path, SEGS)
    with store.transcript_path(s.session_id).open("a", encoding="utf-8") as f:
        f.write('{"timestamp": "00:02:00", "speaker_or_sec')  # crash mid-write
    assert len(store.read_session(s.session_id).segments) == 3


def test_list_sessions_newest_first_with_report_flag(tmp_path):
    store, a = make_meeting(tmp_path, SEGS, "Old")
    _, b = make_meeting(tmp_path, SEGS, "New")
    analyze_session(a.session_id, cfg=cfg(tmp_path), llm=FakeLLM(handler))
    metas = list_sessions(cfg(tmp_path))
    assert {m["title"]: m["has_report"] for m in metas} == {"Old": True, "New": False}
    assert metas[0]["created_at"] >= metas[1]["created_at"]


def test_cli_sessions_and_analyze(tmp_path, monkeypatch, capsys):
    make_meeting(tmp_path, SEGS, "Weekly sync")
    monkeypatch.setattr(cli, "load_settings", lambda: cfg(tmp_path))
    monkeypatch.setattr("buddy.services.sessions.load_settings", lambda: cfg(tmp_path))
    assert cli.main(["--sessions"]) == 0
    out = capsys.readouterr().out
    assert "Weekly sync" in out and "meeting" in out and "stopped" in out
    real = cli.analyze_session
    monkeypatch.setattr(cli, "analyze_session", lambda ref, prog, tok, **kw: real(ref, prog, tok, cfg=cfg(tmp_path), llm=FakeLLM(handler), **kw))
    out_pdf = tmp_path / "copy" / "r.pdf"
    assert cli.main(["--analyze", "latest", "--out", str(out_pdf)]) == 0
    assert out_pdf.read_bytes()[:5] == b"%PDF-" and "Action items: 1 (1 verified)" in capsys.readouterr().out
    assert cli.main(["--analyze", "nope"]) == 1
    assert "No session matches" in capsys.readouterr().err


def test_cloud_notice_names_the_host(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "load_settings", lambda: Settings(_env_file=None, llm_base_url="https://generativelanguage.googleapis.com/v1beta/openai/"))
    cli._cloud_notice()
    out = capsys.readouterr().out
    assert "generativelanguage.googleapis.com" in out and "free tier" in out and "humans review" in out
    monkeypatch.setattr(cli, "load_settings", lambda: Settings(_env_file=None, llm_base_url="https://api.groq.com/openai/v1"))
    cli._cloud_notice()
    out = capsys.readouterr().out
    assert "api.groq.com" in out and "free tier" not in out
    monkeypatch.setattr(cli, "load_settings", lambda: Settings(_env_file=None))
    cli._cloud_notice()
    assert capsys.readouterr().out == ""
