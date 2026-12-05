from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from buddy.core.results import ActionItem

_NULLISH = {"", "null", "none", "n/a", "na", "unknown", "unspecified", "-"}
_OPTIONAL_TEXT = ("owner", "deadline_or_context", "timestamp", "quote")


def _str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [s for s in (str(v).strip() for v in value if v is not None) if s]


def _clean_items(value: Any) -> list[dict]:
    """Tolerate sloppy model output: drop broken items instead of failing the whole chunk."""
    if not isinstance(value, list):
        return []
    items: list[dict] = []
    for raw in value:
        if not isinstance(raw, dict):
            continue
        task = raw.get("task")
        if not isinstance(task, str) or not task.strip():
            continue
        item: dict[str, Any] = {"task": task.strip()}
        for key in _OPTIONAL_TEXT:
            v = raw.get(key)
            if v is None:
                continue
            v = str(v).strip()
            if v.lower() not in _NULLISH:
                item[key] = v
        items.append(item)  # "verified" from the model is ignored on purpose
    return items


class ChunkResult(BaseModel):
    """Strict-JSON output of the map step for one chunk."""

    model_config = ConfigDict(extra="ignore")

    summary: str = ""
    takeaways: list[str] = Field(default_factory=list)
    action_items: list[ActionItem] = Field(default_factory=list)
    open_questions_or_risks: list[str] = Field(default_factory=list)

    @field_validator("summary", mode="before")
    @classmethod
    def _summary(cls, v: Any) -> str:
        return "" if v is None else str(v).strip()

    @field_validator("takeaways", "open_questions_or_risks", mode="before")
    @classmethod
    def _lists(cls, v: Any) -> list[str]:
        return _str_list(v)

    @field_validator("action_items", mode="before")
    @classmethod
    def _items(cls, v: Any) -> list[dict]:
        return _clean_items(v)

    @model_validator(mode="before")
    @classmethod
    def _looks_like_notes(cls, data: Any) -> Any:
        """Empty lists are a valid answer (a recap with nothing new); an object with none of our keys is junk."""
        keys = ("summary", "takeaways", "action_items", "open_questions_or_risks")
        if not isinstance(data, dict) or not any(k in data for k in keys):
            raise ValueError("none of the expected keys are present")
        return data

    @property
    def is_empty(self) -> bool:
        return not (self.summary or self.takeaways or self.action_items or self.open_questions_or_risks)


class ReduceResult(BaseModel):
    """Output of the reduce step: only the executive summary and top takeaways."""

    model_config = ConfigDict(extra="ignore")

    executive_summary: str
    key_takeaways: list[str] = Field(default_factory=list)
    open_questions_or_risks: list[str] = Field(default_factory=list)

    @field_validator("executive_summary", mode="before")
    @classmethod
    def _summary(cls, v: Any) -> str:
        return "" if v is None else str(v).strip()

    @field_validator("key_takeaways", "open_questions_or_risks", mode="before")
    @classmethod
    def _takeaways(cls, v: Any) -> list[str]:
        return _str_list(v)

    @model_validator(mode="after")
    def _not_empty(self) -> "ReduceResult":
        if not self.executive_summary:
            raise ValueError("executive_summary is empty")
        return self
