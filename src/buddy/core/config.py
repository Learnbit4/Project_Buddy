from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="BUDDY_", extra="ignore")

    # STT
    stt_provider: Literal["local", "groq", "deepgram"] = "local"
    stt_model: str = "tiny.en"
    stt_compute_type: str = "int8"
    stt_cpu_threads: int = 0  # 0 = library default

    # LLM (any OpenAI-compatible endpoint)
    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: str = "ollama"
    llm_model: str = "buddy-qwen3b"
    llm_timeout_s: float = 1800.0

    # Analysis (map-reduce)
    analysis_chunk_tokens: int = 2200
    analysis_overlap_tokens: int = 200

    # Live capture
    vad_silence_ms: int = 600  # silence that ends a spoken segment
    max_segment_s: float = 15.0  # hard cap on one segment sent to STT

    # Storage and audio
    data_dir: Path = Path("data")
    loopback_device_id: int | None = None
    mic_device_id: int | None = None


def load_settings(**overrides) -> Settings:
    return Settings(**overrides)
