from __future__ import annotations

import time
from urllib.parse import urlparse

from buddy.core.cancel import CancelToken
from buddy.core.errors import BuddyError, ProviderError
from buddy.core.ports import LLMReply

_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def _is_local(base_url: str) -> bool:
    return urlparse(base_url).hostname in _LOCAL_HOSTS


class OpenAICompatLLM:
    """One client for Ollama, Groq, Gemini and OpenAI: they differ only by config."""

    def __init__(self, base_url: str, api_key: str, model: str, timeout_s: float | None = None):
        from openai import OpenAI  # lazy

        self._base_url = base_url.rstrip("/")
        self._model = model
        # Cloud endpoints return intermittent 503/429: let the SDK retry with backoff
        # (it honours Retry-After). Local Ollama never gets retries.
        local = _is_local(self._base_url)
        retries = 0 if local else 3
        # A slow local 3B model may need many minutes; a cloud call that is silent for 2 minutes is stuck.
        timeout = timeout_s if timeout_s is not None else (1800.0 if local else 120.0)
        self._client = OpenAI(
            base_url=self._base_url, api_key=api_key, timeout=timeout, max_retries=retries
        )

    def complete(
        self,
        system: str,
        user: str,
        *,
        max_tokens: int = 512,
        json_mode: bool = False,
        temperature: float = 0.2,
        cancel: CancelToken | None = None,
    ) -> LLMReply:
        kwargs: dict = dict(
            model=self._model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            max_tokens=max_tokens,
            temperature=temperature,
            stream=True,
            stream_options={"include_usage": True},
        )
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        t0 = time.perf_counter()
        first: float | None = None
        parts: list[str] = []
        prompt_tokens = completion_tokens = None
        try:
            stream = self._client.chat.completions.create(**kwargs)
            for chunk in stream:
                if cancel is not None:
                    cancel.check()
                if getattr(chunk, "usage", None):
                    prompt_tokens = chunk.usage.prompt_tokens
                    completion_tokens = chunk.usage.completion_tokens
                if chunk.choices:
                    delta = chunk.choices[0].delta.content
                    if delta:
                        if first is None:
                            first = time.perf_counter() - t0
                        parts.append(delta)
        except BuddyError:
            raise  # includes Cancelled
        except Exception as exc:  # noqa: BLE001 - normalize SDK errors
            raise ProviderError(f"LLM call failed: {exc}") from exc

        return LLMReply(
            text="".join(parts),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            first_token_s=first,
            total_s=time.perf_counter() - t0,
        )

    def unload(self) -> None:
        """Ask a LOCAL Ollama server to drop the model from RAM. No-op for cloud URLs."""
        if not _is_local(self._base_url):
            return
        root = self._base_url[: -len("/v1")] if self._base_url.endswith("/v1") else self._base_url
        try:
            import httpx

            httpx.post(f"{root}/api/generate", json={"model": self._model, "keep_alive": 0}, timeout=30)
        except Exception:  # noqa: BLE001 - best effort
            pass
