from __future__ import annotations

import importlib
import multiprocessing as mp
import queue
import signal
import sys
import time
from typing import Any

_STT_FIELDS = ("stt_provider", "stt_model", "stt_compute_type", "stt_cpu_threads", "stt_low_priority",
               "stt_api_key", "stt_base_url", "stt_cloud_model", "stt_language", "stt_allowed_languages")


def _ignore_interrupts() -> None:
    """Ctrl-C goes to every process on the console. Only the parent decides when to stop."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.kernel32.SetConsoleCtrlHandler(None, True)  # ignore CTRL_C_EVENT for this process
        except Exception:  # noqa: BLE001 - best effort
            pass


def _lower_priority() -> None:
    """Keep Teams responsive on a 2-core laptop: the transcriber yields to everything else."""
    try:
        import psutil

        proc = psutil.Process()
        proc.nice(getattr(psutil, "BELOW_NORMAL_PRIORITY_CLASS", 10))
    except Exception:  # noqa: BLE001 - best effort
        pass


def _build_engine(fields: dict[str, Any], engine_spec: str | None):
    if engine_spec:  # "package.module:function", used by tests
        module, _, func = engine_spec.partition(":")
        return getattr(importlib.import_module(module), func)()
    from buddy.adapters.registry import build_stt
    from buddy.core.config import Settings

    return build_stt(Settings(_env_file=None, **fields))


def worker_main(fields: dict[str, Any], engine_spec: str | None, in_q, out_q) -> None:
    """Child process: load the model once, transcribe jobs until the None sentinel, then exit."""
    _ignore_interrupts()
    if fields.get("stt_low_priority", True):
        _lower_priority()
    try:
        engine = _build_engine(fields, engine_spec)
    except Exception as exc:  # noqa: BLE001
        out_q.put(("fatal", f"STT model failed to load: {exc!r}"))
        return
    out_q.put(("ready",))
    while (job := in_q.get()) is not None:
        seq, stream, t_start, pcm = job
        try:
            t0 = time.perf_counter()
            utts = engine.transcribe(pcm)
            elapsed = time.perf_counter() - t0
            out_q.put(("done", seq, stream, t_start, [(u.start, u.end, u.text) for u in utts],
                       elapsed, len(pcm) / 32000))
        except Exception as exc:  # noqa: BLE001
            out_q.put(("error", seq, stream, t_start, repr(exc)))
    try:
        engine.close()
    finally:
        out_q.put(("closed",))


class SubprocessSTT:
    """Runs the STT engine in a child process so its RAM is returned to Windows when it exits."""

    def __init__(self, stt_fields: dict[str, Any], engine_spec: str | None = None):
        ctx = mp.get_context("spawn")
        self._in = ctx.Queue()
        self._out = ctx.Queue()
        self._proc = ctx.Process(
            target=worker_main, args=(stt_fields, engine_spec, self._in, self._out), name="buddy-stt", daemon=True
        )

    @staticmethod
    def fields_from(cfg) -> dict[str, Any]:
        return {k: getattr(cfg, k) for k in _STT_FIELDS}

    def start(self) -> None:
        self._proc.start()

    def submit(self, seq: int, stream: str, t_start: float, pcm: bytes) -> None:
        self._in.put((seq, stream, t_start, pcm))

    def get(self, timeout: float = 0.5):
        try:
            return self._out.get(timeout=timeout)
        except queue.Empty:
            return None

    def stop_input(self) -> None:
        self._in.put(None)

    def alive(self) -> bool:
        return self._proc.is_alive()

    def close(self, timeout: float = 5.0) -> None:
        self._proc.join(timeout)
        if self._proc.is_alive():
            self._proc.terminate()
            self._proc.join(2)
        for q in (self._in, self._out):
            q.cancel_join_thread()
            q.close()
