from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from buddy.core.cancel import CancelToken


@dataclass(frozen=True)
class Utterance:
    start: float  # seconds from start of the audio passed in
    end: float
    text: str


@dataclass(frozen=True)
class AudioChunk:
    stream: Literal["remote", "you"]
    pcm: bytes  # 16 kHz mono int16, RAM only
    t_start: float  # seconds since capture started


@dataclass(frozen=True)
class AudioDevice:
    index: int
    name: str
    kind: Literal["loopback", "input"]  # loopback = what the speakers play (the remote side)
    channels: int
    sample_rate: int
    is_default: bool = False


@dataclass(frozen=True)
class LLMReply:
    text: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    first_token_s: float | None = None
    total_s: float | None = None


class STTEngine(Protocol):
    def transcribe(self, pcm: bytes, sample_rate: int = 16000) -> list[Utterance]: ...

    def close(self) -> None: ...


class LLMClient(Protocol):
    def complete(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int = 512,
        json_mode: bool = False,
        temperature: float = 0.2,
        cancel: CancelToken | None = None,
    ) -> LLMReply: ...

    def unload(self) -> None:
        """Free the model's RAM if the provider is a local server. No-op for cloud."""
        ...


class AudioSource(Protocol):
    def start(self) -> None: ...

    def read(self, timeout: float = 1.0) -> AudioChunk | None: ...

    def stop(self) -> None: ...
