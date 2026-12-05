from __future__ import annotations

import io
import wave
from typing import Any

from buddy.core.errors import BuddyError, ProviderError
from buddy.core.ports import Utterance

# Whisper's own "this is not speech" heuristics: hallucinated loops and noise fail one of these.
_MAX_COMPRESSION_RATIO = 2.4
_NO_SPEECH_PROB = 0.6
_MIN_AVG_LOGPROB = -1.0


_NAMES = {"en": "english", "sw": "swahili", "fr": "french", "de": "german", "es": "spanish", "pt": "portuguese",
          "it": "italian", "ru": "russian", "ar": "arabic", "hi": "hindi", "zh": "chinese", "ja": "japanese", "ko": "korean"}
_NON_LATIN = {"ru", "ar", "hi", "zh", "ja", "ko"}


def _allowed_set(csv: str) -> frozenset[str]:
    out: set[str] = set()
    for code in (c.strip().lower() for c in csv.split(",") if c.strip()):
        out.add(code)
        if code in _NAMES:
            out.add(_NAMES[code])  # the API may report "english" or "en"
    return frozenset(out)


def _mostly_non_latin(text: str) -> bool:
    letters = [ch for ch in text if ch.isalpha()]
    return bool(letters) and sum(ord(ch) > 0x24F for ch in letters) / len(letters) > 0.5


def _wav(pcm: bytes, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def _get(seg: Any, key: str, default: Any = None) -> Any:
    return seg.get(key, default) if isinstance(seg, dict) else getattr(seg, key, default)


class GroqCloudSTT:
    """Hosted Whisper (large-v3-turbo) through Groq's OpenAI-compatible endpoint.

    Your call AUDIO LEAVES THIS LAPTOP when this engine is used. Opt-in via BUDDY_STT_PROVIDER=groq.
    """

    def __init__(self, api_key: str, base_url: str, model: str, language: str | None = None,
                 allowed_languages: str = "", *, client=None):
        if client is None:
            from openai import OpenAI  # lazy

            client = OpenAI(api_key=api_key, base_url=base_url, timeout=120.0, max_retries=3)  # SDK honours Retry-After on 429
        self._client = client
        self._model = model
        self._language = language or None
        # Only meaningful when the language is auto-detected; a forced language needs no filter.
        self._allowed = frozenset() if self._language else _allowed_set(allowed_languages)
        self._latin_only = bool(self._allowed) and not any(c in _NON_LATIN for c in self._allowed)

    def transcribe(self, pcm: bytes, sample_rate: int = 16000) -> list[Utterance]:
        if sample_rate != 16000:
            raise ProviderError("GroqCloudSTT expects 16 kHz mono int16 PCM")
        if len(pcm) < 16000 * 2 * 0.3:  # under 0.3 s: nothing worth a request
            return []
        kwargs: dict[str, Any] = dict(
            file=("segment.wav", _wav(pcm)),
            model=self._model,
            response_format="verbose_json",
            timestamp_granularities=["segment"],
            temperature=0.0,
        )
        if self._language:
            kwargs["language"] = self._language
        try:
            result = self._client.audio.transcriptions.create(**kwargs)
        except BuddyError:
            raise
        except Exception as exc:  # noqa: BLE001 - normalize SDK errors
            raise ProviderError(f"Cloud transcription failed: {exc}") from exc

        detected = str(_get(result, "language", "") or "").strip().lower()
        if self._allowed and detected and detected not in self._allowed:
            return []  # e.g. French/Russian "detected" in room noise
        segments = _get(result, "segments") or []
        out: list[Utterance] = []
        for seg in segments:
            text = (_get(seg, "text", "") or "").strip()
            if not text or (self._latin_only and _mostly_non_latin(text)):
                continue
            if (_get(seg, "compression_ratio", 0.0) or 0.0) > _MAX_COMPRESSION_RATIO:
                continue  # repetition loop
            if (_get(seg, "no_speech_prob", 0.0) or 0.0) > _NO_SPEECH_PROB and (
                _get(seg, "avg_logprob", 0.0) or 0.0
            ) < _MIN_AVG_LOGPROB:
                continue  # model was guessing on non-speech
            out.append(Utterance(float(_get(seg, "start", 0.0)), float(_get(seg, "end", 0.0)), text))
        if not segments:  # some responses carry only the full text
            text = (_get(result, "text", "") or "").strip()
            if text and not (self._latin_only and _mostly_non_latin(text)):
                out.append(Utterance(0.0, len(pcm) / 32000, text))
        return out

    def close(self) -> None:
        self._client = None
