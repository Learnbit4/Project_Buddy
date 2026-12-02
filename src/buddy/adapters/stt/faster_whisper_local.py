from __future__ import annotations

import gc

from buddy.core.errors import ProviderError
from buddy.core.ports import Utterance


class FasterWhisperSTT:
    def __init__(self, model_size: str = "tiny.en", compute_type: str = "int8", cpu_threads: int = 0):
        from faster_whisper import WhisperModel  # lazy: heavy import

        self._english_only = model_size.endswith(".en")
        self._model = WhisperModel(
            model_size, device="cpu", compute_type=compute_type, cpu_threads=cpu_threads
        )

    def transcribe(self, pcm: bytes, sample_rate: int = 16000) -> list[Utterance]:
        if sample_rate != 16000:
            raise ProviderError("FasterWhisperSTT expects 16 kHz mono int16 PCM")
        import numpy as np

        audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        segments, _info = self._model.transcribe(
            audio,
            language="en" if self._english_only else None,
            vad_filter=True,
            beam_size=1,
            condition_on_previous_text=False,
        )
        return [Utterance(s.start, s.end, s.text.strip()) for s in segments]

    def close(self) -> None:
        self._model = None
        gc.collect()