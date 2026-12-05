from __future__ import annotations

from pydantic import BaseModel, Field


class ActionItem(BaseModel):
    task: str
    owner: str | None = None
    deadline_or_context: str | None = None
    timestamp: str | None = None
    quote: str | None = None  # verbatim transcript support
    verified: bool = False  # set by analysis.verify, never by the LLM


class AnalysisResult(BaseModel):
    executive_summary: str
    key_takeaways: list[str] = Field(default_factory=list)
    action_items: list[ActionItem] = Field(default_factory=list)
    open_questions_or_risks: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)  # degraded chunks, skipped chunks, fallbacks
    chunks: int = 0  # how many chunks the text was split into (1 = single pass)
