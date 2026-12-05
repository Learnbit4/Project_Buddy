from __future__ import annotations

import argparse
import shutil
import signal
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from buddy.core.cancel import CancelToken
from buddy.core.config import load_settings
from buddy.core.errors import BuddyError, Cancelled
from buddy.core.events import Failed, Progress, SegmentAdded
from buddy.services.audio_check import check_bleed, list_devices
from buddy.services.documents import analyze_document
from buddy.services.meeting import MeetingSession, format_timestamp
from buddy.services.sessions import analyze_session, list_sessions

_STAGE_NAMES = {"ingest": "Reading", "map": "Analyzing", "reduce": "Summarizing",
                "verify": "Verifying", "export": "Writing PDF", "bleed": "Recording test"}

CONSENT_LOCAL = (
    "Before you start: everyone on the call must know it is being recorded and transcribed.\n"
    "Kenya's Data Protection Act applies to personal data in the recording. Audio stays in RAM and is never saved;\n"
    "the transcript is saved locally and only leaves this laptop if you later analyze it with a cloud model."
)
CONSENT_CLOUD = (
    "Before you start: everyone on the call must know it is being recorded and transcribed.\n"
    "Kenya's Data Protection Act applies to personal data in the recording.\n"
    "CLOUD TRANSCRIPTION IS ON: the call audio is sent to {host} to be transcribed. Buddy never saves audio to disk,\n"
    "but the provider receives it. The transcript is saved locally; analysis later sends its text to your LLM provider."
)


def consent_text() -> str:
    cfg = load_settings()
    if cfg.stt_provider == "local":
        return CONSENT_LOCAL
    return CONSENT_CLOUD.format(host=urlparse(cfg.stt_base_url).hostname or cfg.stt_provider)


class _Line:
    """One status line that is redrawn in place. Plain \\r + spaces: no ANSI codes (legacy consoles print them)."""

    def __init__(self) -> None:
        self._n = 0
        self._lock = threading.Lock()

    def show(self, text: str) -> None:
        with self._lock:
            pad = max(0, self._n - len(text))
            print("\r" + text + " " * pad, end="", flush=True)
            self._n = len(text)

    def clear(self) -> None:
        with self._lock:
            print("\r" + " " * self._n + "\r", end="", flush=True)
            self._n = 0

    def println(self, text: str) -> None:
        with self._lock:
            print("\r" + text + " " * max(0, self._n - len(text)), flush=True)
            self._n = 0


def _install_sigint(token: CancelToken, line: _Line, message: str) -> None:
    def handler(signum, frame):  # first Ctrl-C cancels cleanly, second one forces
        if token.cancelled:
            raise KeyboardInterrupt
        token.cancel()
        line.println(message)

    signal.signal(signal.SIGINT, handler)


def _cloud_notice() -> None:
    """Analysis sends text to the configured LLM. Say so when that is not this laptop, and say what Google's terms mean."""
    host = urlparse(load_settings().llm_base_url).hostname or ""
    if host in ("localhost", "127.0.0.1", "::1"):
        return
    print(f"Note: the text is sent to {host} for analysis.")
    if host.endswith("googleapis.com"):
        print("      On Google's free tier, Google may use this text and have humans review it "
              "(ai.google.dev/gemini-api/terms). Do not analyze confidential meetings on a free-tier key.")


def _run_job(job, out: Path | None) -> int:
    """Run an analysis job(show, token) -> SummaryRun with progress, Ctrl-C cancel and a result summary."""
    token, line = CancelToken(), _Line()
    _install_sigint(token, line, "Cancelling after the current request... (Ctrl-C again to force quit)")
    state = {"text": "Starting", "since": time.monotonic()}
    done = threading.Event()

    def beat() -> None:  # a slow cloud call must look alive, not frozen
        while not done.wait(1.0):
            line.show(f"{state['text']} ({int(time.monotonic() - state['since'])}s)"[:100])

    def show(p: Progress) -> None:
        detail = f" [{p.message}]" if p.message else ""
        text = f"{_STAGE_NAMES.get(p.stage, p.stage)} {p.done}/{p.total}{detail}"
        if text != state["text"]:
            state.update(text=text, since=time.monotonic())
        line.show(f"{text} (0s)"[:100])

    threading.Thread(target=beat, daemon=True).start()
    try:
        run = job(show, token)
    except Cancelled:
        done.set()
        line.clear()
        print("Cancelled.", file=sys.stderr)
        return 130
    except BuddyError as exc:
        done.set()
        line.clear()
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    done.set()
    line.clear()

    report = run.report_path
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(report, out)
        report = out
    items = run.result.action_items
    print(f"Report: {report}")
    print(f"Action items: {len(items)} ({sum(i.verified for i in items)} verified)")
    for w in run.result.warnings:
        print(f"Warning: {w}", file=sys.stderr)
    return 0


def _run_file(path: Path, out: Path | None, appendix: bool) -> int:
    _cloud_notice()
    return _run_job(lambda show, tok: analyze_document(path, show, tok, include_transcript=appendix), out)


def _run_analyze(ref: str, out: Path | None, appendix: bool) -> int:
    _cloud_notice()
    return _run_job(lambda show, tok: analyze_session(ref, show, tok, include_transcript=appendix), out)


def _run_sessions() -> int:
    try:
        metas = list_sessions()
    except BuddyError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if not metas:
        print("No saved sessions yet.")
        return 0
    print("id        created (UTC)     type      status     segs  report  title")
    for m in metas:
        when = (m.get("created_at") or "")[:16].replace("T", " ")
        kind = "meeting" if m.get("source_type") == "live_meeting" else "document"
        print(f"{m['session_id'][:8]}  {when:<16}  {kind:<8}  {m.get('status', '?'):<9}  "
              f"{m.get('segments', 0):>4}  {'yes' if m.get('has_report') else 'no':<6}  {m.get('title', '')}")
    print("\nAnalyze one with: python -m buddy --analyze <id or 'latest'>")
    return 0


def _run_list_devices() -> int:
    try:
        devices = list_devices()
    except BuddyError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print("Set BUDDY_LOOPBACK_DEVICE_ID / BUDDY_MIC_DEVICE_ID in .env to pin a device. (*) = Windows default.\n")
    for title, kind in (("Loopback (what your speakers/headphones play = the remote side)", "loopback"),
                        ("Microphones (you)", "input")):
        print(title)
        rows = [d for d in devices if d.kind == kind]
        for d in rows:
            print(f"  {d.index:>3}{'*' if d.is_default else ' '} {d.name}  [{d.channels} ch, {d.sample_rate} Hz]")
        if not rows:
            print("  (none found)")
    return 0


def _run_check_bleed(seconds: float) -> int:
    token, line = CancelToken(), _Line()
    _install_sigint(token, line, "Cancelling...")
    print("Echo check in two phases (about 20 s). Wear your headphones. Stay silent the whole time.")
    last = {"msg": ""}

    def show(p: Progress) -> None:
        if p.message != last["msg"]:
            last["msg"] = p.message
            line.println(p.message)
        line.show(f"  {p.done}/{p.total} s")

    try:
        report = check_bleed(load_settings(), seconds, show, token)
    except Cancelled:
        line.clear()
        return 130
    except BuddyError as exc:
        line.clear()
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    line.clear()
    base = "n/a" if report.baseline_db is None else f"{report.baseline_db:.0f} dBFS"
    rise = "n/a" if report.rise_db is None else f"{report.rise_db:+.0f} dB"
    print(f"Remote level {report.remote_db:.0f} dBFS | mic with audio {report.you_db:.0f} dBFS | "
          f"mic baseline {base} | rise {rise} | match {report.correlation:.2f}")
    print(f"Result: {report.verdict.upper()}: {report.message}")
    return 0 if report.verdict in ("ok", "possible_bleed") else 1


def _run_listen(title: str | None, assume_yes: bool, analyze_after: bool = False) -> int:
    print(consent_text())
    if not assume_yes:
        try:
            input("Press Enter to start recording, Ctrl-C to abort. ")
        except (KeyboardInterrupt, EOFError):
            print("\nAborted.")
            return 130

    line = _Line()
    stop_requested, force = threading.Event(), CancelToken()

    def on_sigint(signum, frame):
        if stop_requested.is_set():
            force.cancel()
            line.println("Skipping the rest of the transcription...")
        else:
            stop_requested.set()

    signal.signal(signal.SIGINT, on_sigint)

    meeting = MeetingSession(load_settings(), title=title)

    def on_event(e) -> None:
        if isinstance(e, SegmentAdded):
            line.println(f"[{e.segment.timestamp}] {e.segment.speaker_or_section}: {e.segment.text}")
        elif isinstance(e, Failed):
            line.println(f"ERROR: {e.error}")
        elif isinstance(e, Progress) and e.message:
            line.println(f"({e.message})")

    meeting.subscribe(on_event)
    try:
        meeting.start()
    except BuddyError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Recording to {meeting.directory}\nCtrl-C once to stop.")
    while not stop_requested.is_set():
        s = meeting.stats()
        if s.state not in ("recording",):
            break
        line.show(f"[REC] {format_timestamp(s.elapsed_s)} | remote {s.remote_db:>4.0f} dB | you {s.you_db:>4.0f} dB | "
                  f"{s.segments} segs | lag {s.lag_s:.0f}s" + ("" if s.stt_ready else " | loading speech model"))
        stop_requested.wait(0.5)

    s = meeting.stats()
    line.println(f"Stopping. {s.lag_s:.0f} s of speech still to transcribe (Ctrl-C again to skip)...")
    try:
        meeting.stop(force)
    except Cancelled as exc:
        print(f"Note: {exc}", file=sys.stderr)
    s = meeting.stats()
    line.clear()
    print(f"Transcript: {meeting.directory / 'transcript.jsonl'}")
    rtf = "n/a" if s.stt_rtf is None else f"{s.stt_rtf:.2f}"
    print(f"{s.segments} segments, {format_timestamp(s.elapsed_s)}, transcriber speed {rtf}x real time "
          "(under 1.0 keeps up). ")
    if s.state != "stopped":
        return 1
    if analyze_after:
        print()
        return _run_analyze(meeting.session_id, None, True)
    print(f"Analyze it with: python -m buddy --analyze {meeting.session_id[:8]}")
    return 0


def _dispatch(args) -> int:
    if args.file:
        return _run_file(args.file, args.out, args.appendix)
    if args.list_devices:
        return _run_list_devices()
    if args.check_bleed:
        return _run_check_bleed(args.seconds)
    if args.sessions:
        return _run_sessions()
    if args.analyze:
        return _run_analyze(args.analyze, args.out, not args.no_appendix)
    if args.listen:
        return _run_listen(args.title, args.yes, args.analyze_after)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="buddy", description="Project Buddy")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--file", type=Path, help="Analyze a document (pdf/docx/md/txt)")
    group.add_argument("--listen", action="store_true", help="Capture a live meeting to transcript.jsonl")
    group.add_argument("--list-devices", action="store_true", help="List audio devices")
    group.add_argument("--check-bleed", action="store_true", help="Test whether the mic hears your headphones")
    group.add_argument("--sessions", action="store_true", help="List saved sessions")
    group.add_argument("--analyze", metavar="ID", help="Analyze a saved meeting: an id, an id prefix or 'latest'")
    parser.add_argument("--out", type=Path, help="Also copy the PDF report to this path (with --file or --analyze)")
    parser.add_argument("--appendix", action="store_true", help="Include the source text in the PDF (with --file)")
    parser.add_argument("--no-appendix", action="store_true", help="Leave the transcript out of the PDF (with --analyze)")
    parser.add_argument("--analyze-after", action="store_true", help="Analyze the meeting when --listen stops")
    parser.add_argument("--title", help="Meeting title (with --listen)")
    parser.add_argument("--yes", action="store_true", help="Skip the Enter prompt after the consent reminder")
    parser.add_argument("--seconds", type=float, default=8.0, help="Length of --check-bleed (default 8)")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # transcripts contain any Unicode; legacy consoles do not

    if not any((args.file, args.list_devices, args.check_bleed, args.sessions, args.analyze, args.listen)):
        parser.print_help()
        return 2
    try:
        return _dispatch(args)
    except BuddyError as exc:  # e.g. an invalid .env value: a message, not a traceback
        print(f"Error: {exc}", file=sys.stderr)
        return 1
