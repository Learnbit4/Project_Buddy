#!/usr/bin/env python
"""Benchmark STT real-time factor, LLM speed and RAM/swap on THIS machine.

Run it with your meeting app open, or the numbers will flatter you.

    python scripts/benchmark.py --audio sample.wav
    python scripts/benchmark.py --skip-llm --audio sample.wav
    python scripts/benchmark.py            # LLM only
"""
from __future__ import annotations

import argparse
import json
import platform
import threading
import time
from datetime import datetime
from pathlib import Path

import psutil

from buddy.adapters.registry import build_llm, build_stt
from buddy.core.config import load_settings

MB = 1024 * 1024

# Heuristic thresholds (not measured truths): two live streams must stay well under real time.
STT_OK_RTF_2STREAMS = 0.6
STT_TIGHT_RTF_2STREAMS = 0.9
LOCAL_SUMMARY_LIMIT_MIN = 30  # your stated acceptable wait is 15-30 minutes

# Rough work for a 90-minute meeting under the map-reduce plan.
MEETING_PROMPT_TOKENS = 25_000  # ~8 map calls (~23k) + reduce (~2k)
MEETING_GEN_TOKENS = 3_200  # 8 x ~300 map outputs + ~800 reduce output

SYSTEM_PROMPT = "You summarize meeting transcripts. Reply with 3 sentences, then a list of action items."
_LINES = [
    "we agreed to move the release to the second week of the month",
    "can you check whether the staging database has the new migration",
    "I am worried the vendor will miss the deadline again",
    "let's have finance confirm the budget before we sign anything",
    "the customer asked for a demo, so someone needs to book a room",
    "I will send the updated spec once legal has reviewed it",
    "does anyone know who owns the onboarding documentation",
    "the latency numbers look fine but the error rate is still high",
]


class PeakTracker:
    """Samples system RAM, swap and Ollama's RSS in a background thread."""

    def __init__(self, interval: float = 0.2) -> None:
        self._interval = interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._self = psutil.Process()
        self.peak_self_mb = 0.0
        self.peak_ollama_mb = 0.0
        self.min_available_mb = float("inf")
        self.peak_swap_mb = 0.0

    def _ollama_rss_mb(self) -> float:
        total = 0
        for p in psutil.process_iter(["name", "memory_info"]):
            try:
                if (p.info["name"] or "").lower().startswith("ollama"):
                    total += p.info["memory_info"].rss
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        return total / MB

    def _sample(self) -> None:
        self.peak_self_mb = max(self.peak_self_mb, self._self.memory_info().rss / MB)
        self.peak_ollama_mb = max(self.peak_ollama_mb, self._ollama_rss_mb())
        self.min_available_mb = min(self.min_available_mb, psutil.virtual_memory().available / MB)
        self.peak_swap_mb = max(self.peak_swap_mb, psutil.swap_memory().used / MB)

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            self._sample()

    def __enter__(self) -> "PeakTracker":
        self._sample()
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        self._thread.join()
        self._sample()

    def as_dict(self) -> dict:
        return {
            "peak_this_process_mb": round(self.peak_self_mb),
            "peak_ollama_mb": round(self.peak_ollama_mb),
            "min_available_mb": round(self.min_available_mb),
            "peak_swap_used_mb": round(self.peak_swap_mb),
        }


def machine_report() -> dict:
    vm, sw = psutil.virtual_memory(), psutil.swap_memory()
    procs = []
    for p in psutil.process_iter(["name", "memory_info"]):
        try:
            procs.append((p.info["memory_info"].rss, p.info["name"] or "?"))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    top: dict[str, float] = {}
    for rss, name in procs:
        top[name] = top.get(name, 0) + rss / MB
    top5 = sorted(top.items(), key=lambda kv: kv[1], reverse=True)[:5]
    return {
        "platform": platform.platform(),
        "cpu_physical": psutil.cpu_count(logical=False),
        "cpu_logical": psutil.cpu_count(logical=True),
        "ram_total_mb": round(vm.total / MB),
        "ram_available_mb": round(vm.available / MB),
        "swap_used_mb": round(sw.used / MB),
        "top_memory_processes_mb": [(n, round(m)) for n, m in top5],
    }


def make_prompt(target_tokens: int) -> str:
    """Synthetic transcript of roughly target_tokens (about 1.3 tokens per word)."""
    words_needed = int(target_tokens / 1.3)
    out: list[str] = []
    words, i = 0, 0
    while words < words_needed:
        line = f"[00:{i // 60 % 60:02d}:{i % 60:02d}] Speaker {i % 3 + 1}: {_LINES[i % len(_LINES)]} (ref {i})."
        out.append(line)
        words += len(line.split())
        i += 1
    return "\n".join(out)


def estimate_meeting_minutes(prompt_tok_s: float, gen_tok_s: float) -> float:
    return (MEETING_PROMPT_TOKENS / prompt_tok_s + MEETING_GEN_TOKENS / gen_tok_s) / 60.0


def bench_stt(cfg, audio_path: Path) -> dict:
    import numpy as np
    from faster_whisper.audio import decode_audio

    audio = decode_audio(str(audio_path), sampling_rate=16000)
    duration = len(audio) / 16000
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes()

    with PeakTracker() as pk:
        t0 = time.perf_counter()
        stt = build_stt(cfg)
        load_s = time.perf_counter() - t0
        t1 = time.perf_counter()
        utts = stt.transcribe(pcm)
        run_s = time.perf_counter() - t1
        stt.close()

    rtf = run_s / duration
    two = rtf * 2
    verdict = "OK" if two < STT_OK_RTF_2STREAMS else "TIGHT" if two < STT_TIGHT_RTF_2STREAMS else "TOO SLOW"
    return {
        "model": cfg.stt_model,
        "audio_seconds": round(duration, 1),
        "load_s": round(load_s, 1),
        "transcribe_s": round(run_s, 1),
        "rtf_one_stream": round(rtf, 2),
        "rtf_two_streams_estimate": round(two, 2),
        "verdict_two_streams": verdict,
        "memory": pk.as_dict(),
        "transcript_preview": " ".join(u.text for u in utts)[:200],
    }


def bench_llm(cfg, target_tokens: int) -> dict:
    llm = build_llm(cfg)
    warm = llm.complete("Reply with OK.", "ping", max_tokens=4)  # first call includes model load
    prompt = make_prompt(target_tokens)
    with PeakTracker() as pk:
        r = llm.complete(SYSTEM_PROMPT, prompt, max_tokens=200)

    estimated_tokens = r.prompt_tokens is None
    prompt_tokens = r.prompt_tokens or int(len(prompt.split()) * 1.3)
    ttft = r.first_token_s or r.total_s or 0.0
    gen_s = max((r.total_s or 0.0) - ttft, 1e-6)
    gen_tokens = r.completion_tokens or max(len(r.text.split()), 1)
    prompt_tok_s = prompt_tokens / max(ttft, 1e-6)
    gen_tok_s = gen_tokens / gen_s
    est_min = estimate_meeting_minutes(prompt_tok_s, gen_tok_s)
    llm.unload()
    time.sleep(2)

    return {
        "base_url": cfg.llm_base_url,
        "model": cfg.llm_model,
        "cold_first_call_s": round(warm.total_s or 0.0, 1),
        "prompt_tokens": prompt_tokens,
        "prompt_tokens_estimated": estimated_tokens,
        "prompt_processing_tok_s": round(prompt_tok_s, 1),
        "generation_tok_s": round(gen_tok_s, 1),
        "est_90min_summary_minutes": round(est_min, 1),
        "within_limit": est_min <= LOCAL_SUMMARY_LIMIT_MIN,
        "memory": pk.as_dict(),
        "ram_available_after_unload_mb": round(psutil.virtual_memory().available / MB),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--audio", type=Path, help="~60 s speech clip (wav/mp3/m4a)")
    ap.add_argument("--skip-llm", action="store_true")
    ap.add_argument("--llm-tokens", type=int, default=3000, help="prompt size for the LLM test")
    args = ap.parse_args()

    cfg = load_settings()
    results: dict = {"timestamp": datetime.now().isoformat(timespec="seconds"), "machine": machine_report()}
    print("== Machine ==")
    print(json.dumps(results["machine"], indent=2))
    print("Check that your meeting app appears in the top processes above.\n")

    if args.audio:
        print(f"== STT ({cfg.stt_model}) ==")
        results["stt"] = bench_stt(cfg, args.audio)
        print(json.dumps(results["stt"], indent=2), "\n")
    else:
        print("== STT skipped (pass --audio clip.wav) ==\n")

    if not args.skip_llm:
        print(f"== LLM ({cfg.llm_model} @ {cfg.llm_base_url}) ==")
        results["llm"] = bench_llm(cfg, args.llm_tokens)
        print(json.dumps(results["llm"], indent=2), "\n")

    out_dir = cfg.data_dir / "benchmarks"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"bench_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"Saved {out}. Paste everything above back to me.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
