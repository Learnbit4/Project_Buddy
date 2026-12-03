from __future__ import annotations

import json

from buddy.analysis import prompts
from buddy.core.errors import ProviderError
from buddy.core.ports import LLMReply


class FakeLLM:
    """Scripted LLMClient. `handler(kind, user, call_no)` returns str or raises."""

    def __init__(self, handler=None):
        self.calls: list[tuple[str, str]] = []
        self.unloaded = False
        self._handler = handler or default_handler

    def complete(self, system, user, *, max_tokens=512, json_mode=False, temperature=0.2, cancel=None):
        kind = classify(system)
        self.calls.append((kind, user))
        if cancel is not None:
            cancel.check()
        out = self._handler(kind, user, len(self.calls))
        if isinstance(out, Exception):
            raise out
        return LLMReply(text=out)

    def unload(self):
        self.unloaded = True

    def count(self, kind: str) -> int:
        return sum(1 for k, _ in self.calls if k == kind)


def classify(system: str) -> str:
    for kind, tag in (("map", prompts.TASK_MAP), ("bullets", prompts.TASK_BULLETS),
                      ("condense", prompts.TASK_CONDENSE), ("reduce", prompts.TASK_REDUCE)):
        if system.startswith(tag):
            return kind
    raise AssertionError(f"unknown prompt: {system[:40]!r}")


QUOTE = "Dana will send the signed contract to legal by Friday"


def map_json(**over) -> str:
    data = {
        "summary": "A chunk summary.",
        "takeaways": ["A takeaway"],
        "action_items": [{"task": "Send the signed contract to legal", "owner": "Dana",
                          "deadline_or_context": "by Friday", "timestamp": "Page 1", "quote": QUOTE}],
        "open_questions_or_risks": ["Is legal available?"],
    }
    data.update(over)
    return json.dumps(data)


REDUCE_JSON = json.dumps({"executive_summary": "Final summary.", "key_takeaways": ["Top point"]})


def default_handler(kind, user, n):
    if kind == "map":
        return map_json()
    if kind in ("reduce", "condense"):
        return REDUCE_JSON
    return "- bullet one\n- bullet two"


def provider_error():
    return ProviderError("503 overloaded")
