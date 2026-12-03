from __future__ import annotations

import argparse
import shutil
import signal
import sys
import threading
from pathlib import Path

from buddy.core.cancel import CancelToken
from buddy.core.config import load_settings
from buddy.core.errors import BuddyError, Cancelled
from buddy.core.events import Failed, Progress, SegmentAdded
from buddy.services.audio_check import check_bleed, list_devices
from buddy.services.documents import analyze_document
from buddy.services.meeting import MeetingSession, format_timestamp

_STAGE_NAMES = {"ingest": "Reading", "map": "Analyzing", "reduce": "Summarizing",
                "verify": "Verifying", "export": "Writing PDF", "bleed": "Recording test"}

CONSENT = (
    "Before you start: everyone on the call must know it is being recorded and transcribed.\n"
    "Kenya's Data Protection Act applies to personal data in the recording. Audio stays in RAM and is never saved;\n"
    "the transcript is saved locally and only leaves this laptop if you later analyze it with a cloud model."
)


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


def _run_file(path: Path, out: Path | None, appendix: bool) -> int:
    token, line = CancelToken(), _Line()
    _install_sigint(token, line, "Cancelling after the current request... (Ctrl-C again to force quit)")

    def show(p: Progress) -> None:
        detail = f" [{p.message}]" if p.message else ""
        line.show(f"{_STAGE_NAMES.get(p.stage, p.stage)} {p.done}/{p.total}{detail}"[:100])

    try:
        run = analyze_document(path, show, token, include_transcript=appendix)
    except Cancelled:
        line.clear()
        print("Cancelled.", file=sys.stderr)
        return 130
    except BuddyError as exc:
        line.clear()
        print(f"Error: {exc}", file=sys.stderr)
        return 1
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
    print(f"Echo check, {seconds:.0f} s. Put your headphones on, play speech through them (a video is fine),")
    print("and stay completely silent until it finishes.")
    try:
        report = check_bleed(load_settings(), seconds,
                             lambda p: line.show(f"Recording test {p.done}/{p.total} s"), token)
    except Cancelled:
        line.clear()
        return 130
    except BuddyError as exc:
        line.clear()
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    line.clear()
    print(f"Remote level {report.remote_db:.0f} dBFS | mic level {report.you_db:.0f} dBFS | "
          f"match {report.correlation:.2f}")
    print(f"Result: {report.verdict.upper()}: {report.message}")
    return 0 if report.verdict in ("ok", "possible_bleed") else 1


def _run_listen(title: str | None, assume_yes: bool) -> int:
    print(CONSENT)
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
                  f"{s.segments} segs | queue {s.pending}" + ("" if s.stt_ready else " | loading speech model"))
        stop_requested.wait(0.5)

    s = meeting.stats()
    line.println(f"Stopping. Finishing {s.pending} queued segments (Ctrl-C again to skip)...")
    try:
        meeting.stop(force)
    except Cancelled as exc:
        print(f"Note: {exc}", file=sys.stderr)
    s = meeting.stats()
    line.clear()
    print(f"Transcript: {meeting.directory / 'transcript.jsonl'}")
    print(f"{s.segments} segments, {format_timestamp(s.elapsed_s)}. Analysis of live transcripts arrives in Step 4.")
    return 0 if s.state in ("stopped", "cancelled") else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="buddy", description="Project Buddy")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--file", type=Path, help="Analyze a document (pdf/docx/md/txt)")
    group.add_argument("--listen", action="store_true", help="Capture a live meeting to transcript.jsonl")
    group.add_argument("--list-devices", action="store_true", help="List audio devices")
    group.add_argument("--check-bleed", action="store_true", help="Test whether the mic hears your headphones")
    parser.add_argument("--out", type=Path, help="Also copy the PDF report to this path (with --file)")
    parser.add_argument("--appendix", action="store_true", help="Include the source text in the PDF (with --file)")
    parser.add_argument("--title", help="Meeting title (with --listen)")
    parser.add_argument("--yes", action="store_true", help="Skip the Enter prompt after the consent reminder")
    parser.add_argument("--seconds", type=float, default=8.0, help="Length of --check-bleed (default 8)")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # transcripts contain any Unicode; legacy consoles do not

    if args.file:
        return _run_file(args.file, args.out, args.appendix)
    if args.list_devices:
        return _run_list_devices()
    if args.check_bleed:
        return _run_check_bleed(args.seconds)
    if args.listen:
        return _run_listen(args.title, args.yes)
    parser.print_help()
    return 2
