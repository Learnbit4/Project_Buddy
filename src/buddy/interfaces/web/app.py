from __future__ import annotations

import asyncio
import hmac
import os
import re
import shutil
import tempfile
from contextlib import asynccontextmanager
from typing import Callable
from urllib.parse import urlencode

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from pydantic import BaseModel

from buddy.core.config import Settings
from buddy.core.errors import AnalysisError, BuddyError, SessionBusy
from buddy.interfaces.web import assets, render
from buddy.interfaces.web.jobs import JobBusy, JobManager
from buddy.interfaces.web.recorder import Recorder, RecorderBusy
from buddy.services.audio_check import list_devices
from buddy.services.notices import analysis_privacy_notice, recording_consent
from buddy.services.sessions import confirm_phrase, delete_session
from buddy.services.session_view import load_view
from buddy.services.sessions import list_sessions

_ID = re.compile(r"^[0-9a-fA-F-]{4,40}$")
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
UPLOAD_TYPES = (".pdf", ".docx", ".md", ".txt")
_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
        "frame-ancestors 'none'; form-action 'self'; base-uri 'none'; object-src 'self'")


class StartBody(BaseModel):
    title: str | None = None
    consent: bool = False


class StopBody(BaseModel):
    analyze_after: bool = False


class DeleteBody(BaseModel):
    confirm: str = ""


def safe_upload_name(filename: str | None) -> tuple[str, str]:
    """(stem, extension) from an untrusted file name. The name only ever becomes a title, never a path."""
    base = os.path.basename((filename or "").replace("\\", "/")) or "document"
    stem, ext = os.path.splitext(base)
    stem = re.sub(r"[^\w .()\-]", "_", stem)[:80].strip(" .") or "document"
    return stem, ext.lower()


def create_app(cfg: Settings, token: str, *, port: int = 8765, allowed_hosts: set[str] | None = None,
               llm_factory: Callable | None = None, meeting_factory: Callable | None = None):
    """Local dashboard. Three guards: the Host header (DNS rebinding), a secret token (any other local
    program or web page), and a custom header on every POST (cross-site requests). Bind it to 127.0.0.1 only."""
    hosts = allowed_hosts or {f"127.0.0.1:{port}", f"localhost:{port}"}
    jobs = JobManager(cfg, llm_factory)
    recorder = Recorder(cfg, jobs, meeting_factory)

    @asynccontextmanager
    async def lifespan(_app):
        yield
        if recorder.status()["state"] == "recording":
            print("Closing the dashboard: finishing the recording first...")
        await asyncio.to_thread(recorder.shutdown)  # a recording must never be lost to Ctrl-C

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.recorder = recorder

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.headers.get("host", "") not in hosts:
            return PlainTextResponse("Forbidden host.", status_code=403)
        path = request.url.path
        if not path.startswith("/static/"):
            supplied = request.query_params.get("token")
            if supplied is not None and hmac.compare_digest(supplied, token):
                rest = [(k, v) for k, v in request.query_params.multi_items() if k != "token"]
                target = path + (f"?{urlencode(rest)}" if rest else "")
                resp = RedirectResponse(target, status_code=303)
                resp.set_cookie("buddy_token", token, httponly=True, samesite="strict", path="/")
                return resp
            cookie = request.cookies.get("buddy_token", "")
            if not cookie or not hmac.compare_digest(cookie, token):
                return PlainTextResponse("Open the URL printed by `python -m buddy --serve` (it contains a token).",
                                         status_code=401)
            if request.method not in ("GET", "HEAD") and not hmac.compare_digest(
                    request.headers.get("x-buddy-token", ""), token):
                return PlainTextResponse("Missing or wrong X-Buddy-Token header.", status_code=403)
            if path == "/api/upload" and int(request.headers.get("content-length", "0") or 0) > MAX_UPLOAD_BYTES + 65536:
                return JSONResponse({"detail": f"File is larger than {MAX_UPLOAD_BYTES // 1048576} MB."}, status_code=413)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = _CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    def _recording() -> bool:
        return recorder.status()["state"] in ("recording", "stopping")

    def known(ref: str):
        if not _ID.match(ref):
            raise HTTPException(404, "Unknown session.")
        try:
            return load_view(cfg, ref)
        except AnalysisError:
            raise HTTPException(404, "Unknown session.") from None

    @app.get("/static/app.css")
    def css() -> Response:
        return Response(assets.CSS, media_type="text/css")

    @app.get("/static/app.js")
    def js() -> Response:
        return Response(assets.JS, media_type="application/javascript")

    @app.get("/static/theme.js")
    def theme_js() -> Response:
        return Response(assets.THEME_JS, media_type="application/javascript")

    @app.get("/static/record.js")
    def record_js() -> Response:
        return Response(assets.RECORD_JS, media_type="application/javascript")

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return render.index_page(list_sessions(cfg), token, _recording(), analysis_privacy_notice(cfg))

    @app.get("/record", response_class=HTMLResponse)
    def record_page() -> str:
        return render.record_page(recording_consent(cfg), token, _recording())

    @app.get("/api/devices")
    def api_devices() -> JSONResponse:
        try:
            return JSONResponse({"devices": [d.__dict__ for d in list_devices()]})
        except BuddyError as exc:
            return JSONResponse({"error": str(exc)})

    @app.get("/api/record/status")
    def api_record_status() -> JSONResponse:
        return JSONResponse(recorder.status())

    @app.get("/api/record/transcript")
    def api_record_transcript(after: int = 0) -> JSONResponse:
        return JSONResponse(recorder.transcript(after))

    @app.post("/api/record/start")
    def api_record_start(body: StartBody) -> JSONResponse:
        if body.consent is not True:  # the checkbox is not the only guard
            raise HTTPException(400, "Confirm that everyone on the call knows it is being recorded.")
        try:
            return JSONResponse(recorder.start(body.title))
        except (RecorderBusy, SessionBusy) as exc:
            raise HTTPException(409, str(exc)) from None
        except BuddyError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/record/stop")
    def api_record_stop(body: StopBody) -> JSONResponse:
        try:
            return JSONResponse(recorder.stop(body.analyze_after))
        except RecorderBusy as exc:
            raise HTTPException(409, str(exc)) from None

    @app.post("/api/record/skip")
    def api_record_skip() -> JSONResponse:
        if not recorder.skip_drain():
            raise HTTPException(409, "Nothing is waiting to be transcribed.")
        return JSONResponse({"skipping": True})

    @app.get("/s/{ref}", response_class=HTMLResponse)
    def session(ref: str) -> str:
        return render.session_page(known(ref), analysis_privacy_notice(cfg), token, _recording())

    @app.get("/s/{ref}/report.pdf")
    def report(ref: str):
        view = known(ref)
        if view.report_path is None:
            raise HTTPException(404, "This session has no report yet.")
        return FileResponse(view.report_path, media_type="application/pdf",
                            headers={"Content-Disposition": 'inline; filename="report.pdf"'})

    @app.get("/api/sessions")
    def api_sessions() -> JSONResponse:
        return JSONResponse(list_sessions(cfg))

    @app.get("/api/sessions/{ref}")
    def api_session(ref: str) -> JSONResponse:
        v = known(ref)
        return JSONResponse({"meta": v.meta, "result": v.result.model_dump() if v.result else None,
                             "segments": [s.model_dump() for s in v.segments]})

    @app.post("/api/sessions/{ref}/analyze")
    async def api_analyze(ref: str, request: Request) -> JSONResponse:
        view = known(ref)
        if not view.segments:
            raise HTTPException(400, "This session has no transcript to analyze.")
        try:
            body = await request.json()
        except ValueError:
            body = {}
        live = view.meta.get("source_type") == "live_meeting"
        include = bool(body.get("include_transcript", live)) if isinstance(body, dict) else live
        try:
            job = jobs.start(view.meta["session_id"], include)
        except JobBusy as exc:
            raise HTTPException(409, str(exc)) from None
        return JSONResponse(job.public())

    @app.post("/api/sessions/{ref}/delete")
    def api_delete(ref: str, body: DeleteBody) -> JSONResponse:
        view = known(ref)
        sid = view.meta["session_id"]
        rec = recorder.status()
        if rec["session_id"] == sid and rec["state"] in ("recording", "stopping"):
            raise HTTPException(409, "This session is being recorded. Stop the recording first.")
        if jobs.busy_with(sid):
            raise HTTPException(409, "An analysis of this session is running. Cancel it first.")
        try:
            delete_session(cfg, sid, body.confirm)
        except AnalysisError as exc:
            raise HTTPException(400, str(exc)) from None
        return JSONResponse({"deleted": sid})

    @app.post("/api/upload")
    def api_upload(file: UploadFile = File(...), include_transcript: str = Form("0")) -> JSONResponse:
        stem, ext = safe_upload_name(file.filename)
        if ext not in UPLOAD_TYPES:
            raise HTTPException(400, f"Unsupported file type {ext or '(none)'}. Supported: {', '.join(UPLOAD_TYPES)}.")
        tmp = tempfile.mkdtemp(prefix="buddy-upload-")
        path = os.path.join(tmp, stem + ext)

        def cleanup() -> None:
            shutil.rmtree(tmp, ignore_errors=True)

        size = 0
        try:
            with open(path, "wb") as out:
                while chunk := file.file.read(1 << 20):
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        raise HTTPException(413, f"File is larger than {MAX_UPLOAD_BYTES // 1048576} MB.")
                    out.write(chunk)
            if size == 0:
                raise HTTPException(400, "The file is empty.")
            from pathlib import Path

            job = jobs.start_document(Path(path), stem + ext, include_transcript == "1", cleanup)
        except JobBusy as exc:
            cleanup()
            raise HTTPException(409, str(exc)) from None
        except Exception:
            cleanup()
            raise
        return JSONResponse(job.public())

    @app.get("/api/jobs/{job_id}")
    def api_job(job_id: str) -> JSONResponse:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "Unknown job.")
        return JSONResponse(job.public())

    @app.post("/api/jobs/{job_id}/cancel")
    def api_cancel(job_id: str) -> JSONResponse:
        if not jobs.cancel(job_id):
            raise HTTPException(404, "No such running job.")
        return JSONResponse({"cancelling": True})

    return app
