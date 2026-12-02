from __future__ import annotations

from buddy.core.config import Settings
from buddy.core.errors import ConfigError
from buddy.core.ports import LLMClient, STTEngine


def build_stt(cfg: Settings) -> STTEngine:
    if cfg.stt_provider == "local":
        from buddy.adapters.stt.faster_whisper_local import FasterWhisperSTT

        return FasterWhisperSTT(cfg.stt_model, cfg.stt_compute_type, cfg.stt_cpu_threads)
    raise ConfigError(f"STT provider {cfg.stt_provider!r} is not implemented yet")


def build_llm(cfg: Settings) -> LLMClient:
    from buddy.adapters.llm.openai_compat import OpenAICompatLLM

    return OpenAICompatLLM(cfg.llm_base_url, cfg.llm_api_key, cfg.llm_model, cfg.llm_timeout_s)
