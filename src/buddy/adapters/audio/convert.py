from __future__ import annotations

import math

import numpy as np

TARGET_RATE = 16000


def to_mono_16k(raw: bytes, channels: int, rate: int) -> bytes:
    """int16 interleaved PCM at any rate -> 16 kHz mono int16. Pure numpy, RAM only."""
    if not raw:
        return b""
    x = np.frombuffer(raw, dtype=np.int16)
    if channels > 1:
        x = x[: len(x) - len(x) % channels].reshape(-1, channels).astype(np.float32).mean(axis=1)
    else:
        x = x.astype(np.float32)
    if rate != TARGET_RATE:
        if rate % TARGET_RATE == 0:  # e.g. 48000: box-filter decimation (cheap anti-alias)
            k = rate // TARGET_RATE
            x = x[: len(x) - len(x) % k].reshape(-1, k).mean(axis=1)
        else:  # e.g. 44100: smooth over the ratio, then linear interpolation
            k = max(1, int(rate / TARGET_RATE))
            if k > 1:
                x = np.convolve(x, np.ones(k, dtype=np.float32) / k, mode="same")
            n_out = int(len(x) * TARGET_RATE / rate)
            x = np.interp(np.linspace(0, len(x) - 1, n_out), np.arange(len(x)), x)
    return np.clip(np.rint(x), -32768, 32767).astype(np.int16).tobytes()


def rms_db(pcm: bytes) -> float:
    """RMS level in dBFS (about -90 for silence, 0 for full scale)."""
    if not pcm:
        return -90.0
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    rms = math.sqrt(float(np.mean(x * x)))
    return max(-90.0, 20 * math.log10(rms)) if rms > 0 else -90.0
