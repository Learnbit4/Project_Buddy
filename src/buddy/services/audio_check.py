from __future__ import annotations

import time

from buddy.adapters.registry import build_audio, list_audio_devices
from buddy.core.cancel import CancelToken
from buddy.core.config import Settings
from buddy.core.events import Progress, ProgressCallback
from buddy.core.ports import AudioDevice, AudioSource
from buddy.ingestion.live.bleed import BleedReport, analyze_bleed, assemble_timeline


def list_devices() -> list[AudioDevice]:
    return list_audio_devices()


def check_bleed(
    cfg: Settings,
    seconds: float = 8.0,
    on_progress: ProgressCallback | None = None,
    cancel: CancelToken | None = None,
    *,
    audio: AudioSource | None = None,
) -> BleedReport:
    """Record both streams for a few seconds (RAM only) and compare mic against loopback."""
    audio = audio or build_audio(cfg)
    chunks: dict[str, list[tuple[float, bytes]]] = {"remote": [], "you": []}
    audio.start()
    try:
        t0 = time.monotonic()
        while (elapsed := time.monotonic() - t0) < seconds:
            if cancel:
                cancel.check()
            if on_progress:
                on_progress(Progress("bleed", int(elapsed), int(seconds)))
            chunk = audio.read(timeout=0.2)
            if chunk is not None:
                chunks[chunk.stream].append((chunk.t_start, chunk.pcm))
    finally:
        audio.stop()
    return analyze_bleed(assemble_timeline(chunks["remote"], seconds), assemble_timeline(chunks["you"], seconds))
