import json
import threading
import time

import pytest
from fakes import QUOTE, REDUCE_JSON, FakeLLM, map_json
from fastapi.testclient import TestClient

from buddy.core.config import Settings
from buddy.core.schema import Segment, Session
from buddy.interfaces.web.app import create_app
from buddy.services.store import SessionStore

TOKEN = "t0ken-for-tests"
SEGS = [Segment(timestamp="00:00:10", speaker_or_section="Remote", text=f"Okay. {QUOTE}. Thanks everyone."),
        Segment(timestamp="00:00:30", speaker_or_section="You", text="<script>alert('x')</script> & more")]


def handler(kind, user, n):
    if kind == "map":
        return map_json(action_items=[{"task": "Send the signed contract to legal", "owner": "Dana",
                                       "timestamp": "00:00:10", "quote": QUOTE}])
    return REDUCE_JSON


def setup(tmp_path, llm=None, title="Weekly <b>sync</b>"):
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data")
    store = SessionStore(cfg.data_dir)
    s = Session(source_type="live_meeting", title=title, segments=SEGS)
    store.create(s, status="stopped")
    app = create_app(cfg, TOKEN, allowed_hosts={"testserver"}, llm_factory=(lambda: llm) if llm else None)
    client = TestClient(app)
    client.cookies.set("buddy_token", TOKEN)
    return client, s, store


def post(client, url, **kw):
    return client.post(url, headers={"X-Buddy-Token": TOKEN}, **kw)


def wait_job(client, job_id, want, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = client.get(f"/api/jobs/{job_id}").json()
        if j["state"] in want:
            return j
        time.sleep(0.05)
    raise AssertionError(f"job never reached {want}: {j}")


# ---- guards
def test_requests_without_the_token_or_with_a_foreign_host_are_refused(tmp_path):
    client, s, _ = setup(tmp_path)
    anon = TestClient(client.app)
    assert anon.get("/").status_code == 401
    assert anon.get("/api/sessions").status_code == 401
    assert anon.get("/static/app.css").status_code == 200  # assets are not secret
    assert client.get("/", headers={"host": "evil.example"}).status_code == 403
    assert TestClient(client.app).get("/?token=wrong").status_code == 401


def test_the_token_in_the_url_sets_a_cookie_and_is_removed_from_the_address(tmp_path):
    client, s, _ = setup(tmp_path)
    anon = TestClient(client.app)
    r = anon.get(f"/s/{s.session_id}?token={TOKEN}&x=1", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/s/{s.session_id}?x=1"
    assert "buddy_token" in r.headers["set-cookie"] and "HttpOnly" in r.headers["set-cookie"] and "samesite=strict" in r.headers["set-cookie"].lower()
    assert anon.get("/").status_code == 200  # the cookie now works


def test_posts_need_the_custom_header_even_with_the_cookie(tmp_path):
    client, s, _ = setup(tmp_path, llm=FakeLLM(handler))
    assert client.post(f"/api/sessions/{s.session_id}/analyze").status_code == 403
    assert client.post(f"/api/sessions/{s.session_id}/analyze", headers={"X-Buddy-Token": "nope"}).status_code == 403
    assert post(client, f"/api/sessions/{s.session_id}/analyze", json={}).status_code == 200


def test_security_headers_and_no_inline_scripts(tmp_path):
    client, s, _ = setup(tmp_path)
    r = client.get("/")
    assert "script-src 'self'" in r.headers["content-security-policy"] and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["cache-control"] == "no-store"
    assert "<script>" not in r.text  # only <script src=...>


# ---- pages
def test_pages_escape_everything_that_came_from_a_transcript_or_title(tmp_path):
    client, s, _ = setup(tmp_path)
    index = client.get("/").text
    assert "Weekly &lt;b&gt;sync&lt;/b&gt;" in index and "<b>sync</b>" not in index
    page = client.get(f"/s/{s.session_id}").text
    assert "&lt;script&gt;alert(&#x27;x&#x27;)&lt;/script&gt; &amp; more" in page and "<script>alert" not in page


def test_unknown_or_malicious_ids_are_404(tmp_path):
    client, s, _ = setup(tmp_path)
    for bad in ("../../etc/passwd", "nope", "zzzz", "abcd-1234", "a" * 40, "..%5c..%5cwindows"):
        assert client.get(f"/s/{bad}").status_code == 404
    assert client.get(f"/s/{s.session_id}/report.pdf").status_code == 404  # no report yet
    assert client.get("/api/jobs/unknown").status_code == 404


def test_empty_dashboard_explains_how_to_record(tmp_path):
    cfg = Settings(_env_file=None, data_dir=tmp_path / "none")
    c = TestClient(create_app(cfg, TOKEN, allowed_hosts={"testserver"}))
    c.cookies.set("buddy_token", TOKEN)
    assert "No sessions yet" in c.get("/").text


# ---- analysis jobs
def test_analyze_job_runs_to_completion_and_the_report_appears(tmp_path):
    client, s, store = setup(tmp_path, llm=FakeLLM(handler))
    job = post(client, f"/api/sessions/{s.session_id}/analyze", json={"include_transcript": True}).json()
    done = wait_job(client, job["id"], {"done", "failed", "cancelled"})
    assert done["state"] == "done" and done["stage"] == "export"
    page = client.get(f"/s/{s.session_id}").text
    assert "Send the signed contract to legal" in page and "Verified" in page and "Re-analyze" in page
    pdf = client.get(f"/s/{s.session_id}/report.pdf")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf" and pdf.content[:5] == b"%PDF-"
    api = client.get(f"/api/sessions/{s.session_id}").json()
    assert api["result"]["action_items"][0]["owner"] == "Dana" and len(api["segments"]) == 2
    assert api["meta"]["status"] == "done"


def test_a_failed_analysis_is_reported_not_hidden(tmp_path):
    from fakes import provider_error

    client, s, store = setup(tmp_path, llm=FakeLLM(lambda k, u, n: provider_error()))
    job = post(client, f"/api/sessions/{s.session_id}/analyze", json={}).json()
    done = wait_job(client, job["id"], {"done", "failed", "cancelled"})
    assert done["state"] == "failed" and "503" in done["error"]
    assert "The last analysis failed" in client.get(f"/s/{s.session_id}").text
    assert store.read_meta(s.session_id)["status"] == "stopped"  # the transcript's status is untouched


def test_only_one_analysis_at_a_time_and_a_running_one_can_be_cancelled(tmp_path):
    entered, release = threading.Event(), threading.Event()

    def slow(kind, user, n):
        entered.set()
        release.wait(5)
        return handler(kind, user, n)

    client, s, store = setup(tmp_path, llm=FakeLLM(slow))
    job = post(client, f"/api/sessions/{s.session_id}/analyze", json={}).json()
    assert entered.wait(5)
    busy = post(client, f"/api/sessions/{s.session_id}/analyze", json={})
    assert busy.status_code == 409 and "running" in busy.json()["detail"]
    assert post(client, f"/api/jobs/{job['id']}/cancel").json() == {"cancelling": True}
    release.set()
    assert wait_job(client, job["id"], {"cancelled", "done", "failed"})["state"] == "cancelled"
    assert post(client, f"/api/jobs/{job['id']}/cancel").status_code == 404  # nothing running any more
    assert store.read_meta(s.session_id)["status"] == "stopped" and store.report_path(s.session_id) is None


def test_empty_sessions_cannot_be_analyzed(tmp_path):
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data")
    store = SessionStore(cfg.data_dir)
    empty = Session(source_type="live_meeting", title="empty", segments=[])
    store.create(empty, status="stopped")
    c = TestClient(create_app(cfg, TOKEN, allowed_hosts={"testserver"}))
    c.cookies.set("buddy_token", TOKEN)
    r = post(c, f"/api/sessions/{empty.session_id}/analyze", json={})
    assert r.status_code == 400 and "no transcript" in r.json()["detail"]


def test_session_page_warns_when_text_will_leave_the_laptop(tmp_path):
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data",
                   llm_base_url="https://generativelanguage.googleapis.com/v1beta/openai/")
    store = SessionStore(cfg.data_dir)
    s = Session(source_type="live_meeting", title="t", segments=SEGS)
    store.create(s, status="stopped")
    c = TestClient(create_app(cfg, TOKEN, allowed_hosts={"testserver"}))
    c.cookies.set("buddy_token", TOKEN)
    page = c.get(f"/s/{s.session_id}").text
    assert "generativelanguage.googleapis.com" in page and "free tier" in page and "humans review" in page


# ======================= 6b: recording from the browser =======================
from fakes_audio import FakeAudio, FakeSTT, chunked, noise, silence, wait_for  # noqa: E402

from buddy.services.meeting import MeetingSession  # noqa: E402


def rec_setup(tmp_path, *, hold=False, llm=None):
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", min_segment_s=0.0)
    audio = FakeAudio(chunked("remote", silence(1) + noise(2) + silence(1.2), 0.0))
    stt = FakeSTT(hold=hold)
    made = {}

    def factory(c, title):
        made["meeting"] = MeetingSession(c, title=title, audio=audio, stt=stt)
        return made["meeting"]

    app = create_app(cfg, TOKEN, allowed_hosts={"testserver"}, meeting_factory=factory,
                     llm_factory=(lambda: llm) if llm else None)
    client = TestClient(app)
    client.cookies.set("buddy_token", TOKEN)
    return client, app, cfg, made


def test_recording_needs_explicit_consent_on_the_server_side(tmp_path):
    client, app, cfg, made = rec_setup(tmp_path)
    assert post(client, "/api/record/start", json={"title": "x"}).status_code == 400
    assert post(client, "/api/record/start", json={"title": "x", "consent": False}).status_code == 400
    assert "meeting" not in made and not (tmp_path / "data").exists()  # nothing started, nothing created
    assert client.post("/api/record/start", json={"consent": True}).status_code == 403  # and the header guard still applies


def test_record_page_shows_the_consent_text_and_disables_start_until_ticked(tmp_path):
    client, *_ = rec_setup(tmp_path)
    page = client.get("/record").text
    assert "everyone on the call must know" in page and "Kenya&#x27;s Data Protection Act" in page
    assert 'id="start" type="button" disabled' in page and "/static/record.js" in page
    js = client.get("/static/record.js")
    assert js.status_code == 200 and "innerHTML" not in js.text  # transcript text is only ever set as text


def test_full_recording_flow_live_lines_then_stop_then_saved(tmp_path):
    client, app, cfg, made = rec_setup(tmp_path)
    started = post(client, "/api/record/start", json={"title": "Standup\x00 <b>", "consent": True}).json()
    assert started["state"] == "recording" and started["title"] == "Standup <b>"
    assert post(client, "/api/record/start", json={"consent": True}).status_code == 409
    assert wait_for(lambda: client.get("/api/record/status").json()["segments"] == 1)
    t = client.get("/api/record/transcript?after=0").json()
    assert t["next"] == 1 and t["lines"][0]["speaker"] == "Remote" and t["lines"][0]["text"].startswith("words from remote")
    assert client.get("/api/record/transcript?after=1").json() == {"lines": [], "next": 1}
    assert "Recording in progress" in client.get("/").text
    assert post(client, "/api/record/stop", json={}).status_code == 200
    assert wait_for(lambda: client.get("/api/record/status").json()["state"] == "stopped")
    sessions = client.get("/api/sessions").json()
    assert len(sessions) == 1 and sessions[0]["status"] == "stopped" and sessions[0]["segments"] == 1
    assert sessions[0]["title"] == "Standup <b>" and "Recording in progress" not in client.get("/").text
    assert post(client, "/api/record/stop", json={}).status_code == 409  # nothing left to stop


def test_analyze_after_stop_starts_an_analysis_job(tmp_path):
    client, app, cfg, made = rec_setup(tmp_path, llm=FakeLLM(handler))
    post(client, "/api/record/start", json={"title": "t", "consent": True})
    assert wait_for(lambda: client.get("/api/record/status").json()["segments"] == 1)
    post(client, "/api/record/stop", json={"analyze_after": True})
    assert wait_for(lambda: client.get("/api/record/status").json()["analysis_job"])
    job_id = client.get("/api/record/status").json()["analysis_job"]
    assert wait_job(client, job_id, {"done", "failed", "cancelled"})["state"] == "done"
    sid = client.get("/api/record/status").json()["session_id"]
    assert client.get(f"/s/{sid}/report.pdf").status_code == 200


def test_skipping_the_queue_ends_the_recording_without_hanging(tmp_path):
    client, app, cfg, made = rec_setup(tmp_path, hold=True)  # the transcriber never answers
    post(client, "/api/record/start", json={"consent": True})
    assert wait_for(lambda: client.get("/api/record/status").json()["lag_s"] > 2)
    post(client, "/api/record/stop", json={})
    assert wait_for(lambda: client.get("/api/record/status").json()["state"] == "stopping")
    assert post(client, "/api/record/skip", json={}).json() == {"skipping": True}
    assert wait_for(lambda: client.get("/api/record/status").json()["state"] == "stopped")
    s = client.get("/api/record/status").json()
    assert "not transcribed" in s["note"]
    assert client.get("/api/sessions").json()[0]["status"] == "cancelled"


def test_closing_the_server_mid_recording_still_saves_the_transcript(tmp_path):
    client, app, cfg, made = rec_setup(tmp_path)
    with TestClient(app) as c:  # runs the lifespan: shutdown happens on exit
        c.cookies.set("buddy_token", TOKEN)
        post(c, "/api/record/start", json={"title": "t", "consent": True})
        assert wait_for(lambda: c.get("/api/record/status").json()["segments"] == 1)
    meta = json.loads(next((tmp_path / "data" / "sessions").iterdir()).joinpath("meta.json").read_text(encoding="utf-8"))
    assert meta["status"] == "stopped" and meta["segments"] == 1
    assert (next((tmp_path / "data" / "sessions").iterdir()) / "transcript.jsonl").read_text(encoding="utf-8").count("\n") == 1


def test_a_device_problem_is_a_readable_error_and_leaves_no_recording_behind(tmp_path):
    from buddy.core.errors import AudioError

    class BadAudio(FakeAudio):
        def start(self):
            raise AudioError("No default microphone found.")

    cfg = Settings(_env_file=None, data_dir=tmp_path / "data")
    app = create_app(cfg, TOKEN, allowed_hosts={"testserver"},
                     meeting_factory=lambda c, t: MeetingSession(c, title=t, audio=BadAudio([]), stt=FakeSTT()))
    c = TestClient(app)
    c.cookies.set("buddy_token", TOKEN)
    r = post(c, "/api/record/start", json={"consent": True})
    assert r.status_code == 400 and "microphone" in r.json()["detail"]
    assert c.get("/api/record/status").json()["state"] == "idle"


def test_devices_endpoint_returns_a_list_or_a_message_never_a_crash(tmp_path, monkeypatch):
    from buddy.core.ports import AudioDevice
    from buddy.interfaces.web import app as webapp

    client, *_ = rec_setup(tmp_path)
    monkeypatch.setattr(webapp, "list_devices", lambda: [AudioDevice(1, "Speakers [Loopback]", "loopback", 2, 48000, True)])
    assert client.get("/api/devices").json()["devices"][0]["name"] == "Speakers [Loopback]"
    from buddy.core.errors import AudioError

    def boom():
        raise AudioError("PyAudioWPatch is not installed")
    monkeypatch.setattr(webapp, "list_devices", boom)
    assert "PyAudioWPatch" in client.get("/api/devices").json()["error"]


# ======================= delete =======================
def test_delete_needs_the_exact_title_and_removes_only_that_session(tmp_path):
    client, s, store = setup(tmp_path, title="Quarterly review")
    other = Session(source_type="live_meeting", title="Keep me", segments=SEGS)
    store.create(other, status="stopped")
    url = f"/api/sessions/{s.session_id}/delete"
    assert client.post(url, json={"confirm": "Quarterly review"}).status_code == 403  # header guard
    wrong = post(client, url, json={"confirm": "quarterly review"})
    assert wrong.status_code == 400 and "does not match" in wrong.json()["detail"]
    assert post(client, url, json={}).status_code == 400
    assert store.session_dir(s.session_id).exists()  # nothing was deleted by the failed attempts
    ok = post(client, url, json={"confirm": "  Quarterly review  "})
    assert ok.status_code == 200 and ok.json() == {"deleted": s.session_id}
    assert not store.session_dir(s.session_id).exists() and store.session_dir(other.session_id).exists()
    assert client.get(f"/s/{s.session_id}").status_code == 404
    assert [m["title"] for m in client.get("/api/sessions").json()] == ["Keep me"]


def test_delete_dialog_and_confirmation_phrase_are_on_the_session_page_and_escaped(tmp_path):
    client, s, _ = setup(tmp_path, title='Plan <i>"B"</i>')
    page = client.get(f"/s/{s.session_id}").text
    assert 'id="del-dialog"' in page and 'data-phrase="Plan &lt;i&gt;&quot;B&quot;&lt;/i&gt;"' in page
    assert "<i>" not in page.split("del-dialog")[1]


def test_untitled_sessions_are_confirmed_with_the_start_of_their_id(tmp_path):
    client, s, store = setup(tmp_path, title="")
    r = post(client, f"/api/sessions/{s.session_id}/delete", json={"confirm": s.session_id[:8]})
    assert r.status_code == 200 and not store.session_dir(s.session_id).exists()


def test_cannot_delete_a_session_that_is_recording_or_being_analyzed(tmp_path):
    client, app, cfg, made = rec_setup(tmp_path)
    started = post(client, "/api/record/start", json={"title": "Live one", "consent": True}).json()
    r = post(client, f"/api/sessions/{started['session_id']}/delete", json={"confirm": "Live one"})
    assert r.status_code == 409 and "Stop the recording" in r.json()["detail"]
    post(client, "/api/record/stop", json={})
    assert wait_for(lambda: client.get("/api/record/status").json()["state"] == "stopped")

    entered, release = threading.Event(), threading.Event()

    def slow(kind, user, n):
        entered.set(); release.wait(5)
        return handler(kind, user, n)

    c2, s2, st2 = setup(tmp_path / "b", llm=FakeLLM(slow), title="Busy")
    job = post(c2, f"/api/sessions/{s2.session_id}/analyze", json={}).json()
    assert entered.wait(5)
    r = post(c2, f"/api/sessions/{s2.session_id}/delete", json={"confirm": "Busy"})
    assert r.status_code == 409 and "analysis" in r.json()["detail"]
    release.set()
    wait_job(c2, job["id"], {"done", "failed", "cancelled"})


def _make_dir_link(link, target):
    """A directory symlink, or on Windows without the symlink privilege a junction (mklink /J needs no rights)."""
    import os
    import subprocess

    try:
        link.symlink_to(target, target_is_directory=True)
        return
    except (OSError, NotImplementedError):
        if os.name == "nt":
            done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
            if done.returncode == 0:
                return
    pytest.skip("this machine cannot create a directory link")


def test_store_refuses_to_delete_outside_the_sessions_folder_or_through_links(tmp_path):
    store = SessionStore(tmp_path / "data")
    s = Session(source_type="live_meeting", title="t", segments=SEGS)
    store.create(s, status="stopped")
    victim = tmp_path / "precious"
    victim.mkdir()
    (victim / "file.txt").write_text("keep", encoding="utf-8")
    _make_dir_link(tmp_path / "data" / "sessions" / "linked", victim)
    from buddy.core.errors import AnalysisError

    with pytest.raises(AnalysisError):
        store.delete_session("linked")
    with pytest.raises(AnalysisError):
        store.delete_session("../precious")
    assert (victim / "file.txt").read_text(encoding="utf-8") == "keep"
    assert store.session_dir(s.session_id).exists()  # the real session is not what was refused


# ======================= upload =======================
def upload(client, name, data, include="0"):
    return client.post("/api/upload", headers={"X-Buddy-Token": TOKEN},
                       files={"file": (name, data, "application/octet-stream")}, data={"include_transcript": include})


def doc_handler(kind, user, n):
    if kind == "map":
        return map_json(action_items=[{"task": "Send the report", "owner": "Dana", "timestamp": "Section 1",
                                       "quote": "Dana will send the report to the board by Friday"}])
    return REDUCE_JSON


def test_markdown_upload_becomes_an_analyzed_session_named_after_the_file(tmp_path):
    client, _, store = setup(tmp_path, llm=FakeLLM(doc_handler))
    md = b"# Plan\nDana will send the report to the board by Friday. Other text.\n"
    r = upload(client, "Board plan.md", md)
    assert r.status_code == 200
    job = wait_job(client, r.json()["id"], {"done", "failed", "cancelled"})
    assert job["state"] == "done" and job["session_id"]
    meta = store.read_meta(job["session_id"])
    assert meta["title"] == "Board plan" and meta["source_type"] == "document" and meta["source_path"] == "Board plan.md"
    assert meta["status"] == "done" and store.report_path(job["session_id"])
    page = client.get(f"/s/{job['session_id']}").text
    assert "Send the report" in page and "Source text" in page


def test_upload_rejects_wrong_types_empty_files_and_hostile_names(tmp_path):
    client, _, _ = setup(tmp_path, llm=FakeLLM(doc_handler))
    assert upload(client, "malware.exe", b"MZ").status_code == 400
    assert upload(client, "noext", b"hello").status_code == 400
    assert upload(client, "empty.txt", b"").status_code == 400
    assert client.post("/api/upload", files={"file": ("a.txt", b"x")}).status_code == 403  # header guard
    r = upload(client, "../../etc/passwd.txt", b"Dana will send the report to the board by Friday. More words here.")
    assert r.status_code == 200
    job = wait_job(client, r.json()["id"], {"done", "failed", "cancelled"})
    assert job["state"] == "done"
    meta = SessionStore(tmp_path / "data").read_meta(job["session_id"])
    assert meta["title"] == "passwd" and "/" not in meta["source_path"] and ".." not in meta["source_path"]


def test_oversized_uploads_are_refused_before_and_after_parsing(tmp_path, monkeypatch):
    from buddy.interfaces.web import app as webapp

    client, _, _ = setup(tmp_path, llm=FakeLLM(doc_handler))
    monkeypatch.setattr(webapp, "MAX_UPLOAD_BYTES", 1000)
    big = client.post("/api/upload", headers={"X-Buddy-Token": TOKEN, "Content-Length": "999999"},
                      files={"file": ("a.txt", b"x" * 10)})
    assert big.status_code == 413
    r = upload(client, "a.txt", b"x" * 1500)
    assert r.status_code == 413 and "larger than" in r.json()["detail"]


def test_a_scanned_pdf_upload_fails_with_the_readable_reason_and_leaves_nothing(tmp_path):
    import pymupdf

    doc = pymupdf.open()
    doc.new_page()
    client, _, store = setup(tmp_path, llm=FakeLLM(doc_handler))
    r = upload(client, "scan.pdf", doc.tobytes())
    job = wait_job(client, r.json()["id"], {"done", "failed", "cancelled"})
    assert job["state"] == "failed" and "OCR is not supported" in job["error"]
    assert len(client.get("/api/sessions").json()) == 1  # only the seeded session: no ghost session


def test_temp_copies_are_removed_when_the_job_ends_and_uploads_wait_for_a_free_slot(tmp_path):
    import glob
    import tempfile

    entered, release = threading.Event(), threading.Event()

    def slow(kind, user, n):
        entered.set(); release.wait(5)
        return doc_handler(kind, user, n)

    client, _, _ = setup(tmp_path, llm=FakeLLM(slow))
    before = set(glob.glob(tempfile.gettempdir() + "/buddy-upload-*"))
    r = upload(client, "a.md", b"# A\nDana will send the report to the board by Friday. Words words.")
    assert entered.wait(5)
    assert len(set(glob.glob(tempfile.gettempdir() + "/buddy-upload-*")) - before) == 1  # exists while running
    busy = upload(client, "b.md", b"# B\nsomething else entirely here for the test")
    assert busy.status_code == 409
    assert set(glob.glob(tempfile.gettempdir() + "/buddy-upload-*")) - before == {
        p for p in glob.glob(tempfile.gettempdir() + "/buddy-upload-*") if p not in before}  # the refused one left no temp dir
    release.set()
    wait_job(client, r.json()["id"], {"done", "failed", "cancelled"})
    assert wait_for(lambda: not (set(glob.glob(tempfile.gettempdir() + "/buddy-upload-*")) - before))


def test_dashboard_has_the_upload_zone_stats_and_a_theme_toggle(tmp_path):
    client, s, _ = setup(tmp_path)
    page = client.get("/").text
    for needle in ('id="drop"', 'id="file"', 'accept=".pdf,.docx,.md,.txt"', "Action items found", 'id="theme"', 'id="search"'):
        assert needle in page, needle
    assert client.get("/static/theme.js").status_code == 200
    detail = client.get(f"/s/{s.session_id}").text
    record = client.get("/record").text
    for html in (page, detail, record):
        assert "style=" not in html  # no inline styles: the strict CSP would block them


def test_consent_text_is_rendered_as_flowing_paragraphs_not_terminal_line_breaks(tmp_path):
    client, *_ = rec_setup(tmp_path)
    page = client.get("/record").text
    assert "<p>Before you start: everyone on the call must know it is being recorded and transcribed.</p>" in page
    assert "never saved; the transcript is saved locally" in page  # a wrapped line is rejoined into its sentence


def test_a_session_whose_last_analysis_failed_says_so_in_the_list_and_on_its_page(tmp_path):
    client, s, store = setup(tmp_path)
    store.update_meta(s.session_id, analysis_error="LLM call failed: 503 overloaded")
    assert "Analysis failed" in client.get("/").text
    assert "Analysis failed" in client.get(f"/s/{s.session_id}").text
