from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from buddy.core.errors import ConfigError


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="BUDDY_", extra="ignore")

    # STT
    stt_provider: Literal["local", "groq", "deepgram"] = "local"
    stt_model: str = "tiny.en"
    stt_compute_type: str = "int8"
    stt_cpu_threads: int = 0  # 0 = library default
    stt_low_priority: bool = True  # live STT process yields CPU to Teams; set false to compare lag
    # Cloud STT (stt_provider="groq"): call audio is sent to this endpoint. Off unless you opt in.
    stt_api_key: str = ""
    stt_base_url: str = "https://api.groq.com/openai/v1"
    stt_cloud_model: str = "whisper-large-v3-turbo"
    stt_language: str | None = None  # None = auto-detect; "en" forces English (Swahili words become nonsense)
    stt_allowed_languages: str = "en,sw"  # auto-detect only: drop clips detected as anything else (hallucinated French/Russian)

    # LLM (any OpenAI-compatible endpoint)
    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: str = "ollama"
    llm_model: str = "buddy-qwen3b"
    llm_timeout_s: float | None = None  # None = 1800 s for local Ollama, 120 s for cloud endpoints

    # Analysis (map-reduce)
    analysis_chunk_tokens: int = 2200
    analysis_overlap_tokens: int = 200

    # Live capture
    vad_silence_ms: int = 600  # silence that ends a segment once it is long enough
    min_segment_s: float = 10.0  # Whisper pays for a full 30 s window per call: batch speech up to this long
    vad_long_silence_ms: int = 2500  # ...unless the silence is this long (a real pause: send now)
    max_segment_s: float = 25.0  # hard cap on one segment sent to STT (Whisper's window is 30 s)

    # Storage and audio
    data_dir: Path = Path("data")
    loopback_device_id: int | None = None
    mic_device_id: int | None = None


    @field_validator("loopback_device_id", "mic_device_id", mode="before")
    @classmethod
    def _device_id(cls, v: Any) -> Any:
        """Accept '10', an empty value, or a whole line pasted from --list-devices ('10* Speakers ...')."""
        if isinstance(v, str):
            if not v.strip():
                return None
            m = re.match(r"\s*(\d+)", v)
            if m:
                return int(m.group(1))
        return v


def load_settings(**overrides) -> Settings:
    try:
        return Settings(**overrides)
    except ValidationError as exc:
        lines = []
        for e in exc.errors():
            name = "BUDDY_" + str(e["loc"][0]).upper() if e["loc"] else "settings"
            shown = "" if "key" in name.lower() else f" (got {str(e.get('input'))[:40]!r})"
            lines.append(f"  {name}: {e['msg']}{shown}")
        raise ConfigError("Invalid value in .env or the environment:\n" + "\n".join(lines) +
                          "\nFix or remove that line in .env.") from None
