from __future__ import annotations

TASK_MAP = "TASK: extract structured notes from ONE chunk."
TASK_BULLETS = "TASK: plain bullet notes (fallback)."
TASK_CONDENSE = "TASK: condense partial notes."
TASK_REDUCE = "TASK: write the final executive summary."

_SCHEMA_MAP = """{
  "summary": "2-4 sentences on what this chunk covers",
  "takeaways": ["important points, decisions or facts; at most 6"],
  "action_items": [
    {
      "task": "what must be done",
      "owner": "person's name, or null",
      "deadline_or_context": "date or condition, or null",
      "timestamp": "the label in square brackets at the start of the line containing the quote",
      "quote": "one sentence copied character for character from the text"
    }
  ],
  "open_questions_or_risks": ["unresolved questions, risks, blockers"]
}"""

_SCHEMA_REDUCE = """{
  "executive_summary": "one paragraph of 4-8 sentences",
  "key_takeaways": ["the 5-8 most important points, most important first"],
  "open_questions_or_risks": ["at most 6 questions, risks or blockers that are still unresolved; merge repeats; skip routine observations"]
}"""


def _noun(source_type: str) -> str:
    return "meeting transcript" if source_type == "live_meeting" else "document"


def map_system(source_type: str) -> str:
    noun = _noun(source_type)
    speakers = (
        ' Lines are labelled with a speaker: "Remote" is everyone on the call except the user, '
        '"You" is the user. Do not treat these labels as names.'
        if source_type == "live_meeting"
        else ""
    )
    todo = (
        "a task someone commits to or is asked to do"
        if source_type == "live_meeting"
        else "a task, requirement or instruction the text explicitly says someone must do"
    )
    return f"""{TASK_MAP}
You take notes on one chunk of a {noun}. Use ONLY the text given. Never invent names, dates, owners or tasks.{speakers}
Reply with ONE JSON object and nothing else, with exactly these keys:
{_SCHEMA_MAP}
Rules:
- An action item is {todo}. Do not turn general facts into tasks.
- "quote" must be copied exactly from the text and be at most 200 characters. If you cannot quote it, leave the item out.
- "owner" must be a person's name that appears in the text; otherwise null.
- Part of the start of this chunk may repeat the end of the previous chunk; that is expected.
- Write the summary and takeaways as if describing the whole text. Never use the words "chunk", "excerpt" or "this part".
- Use [] for empty lists."""


def map_user(title: str, index: int, total: int, text: str, known_tasks: list[str] | None = None) -> str:
    known = ""
    if known_tasks:
        listed = "\n".join(f"- {t}" for t in known_tasks)
        known = (
            "Tasks already extracted from earlier parts. Do NOT extract them again, even if this text repeats, "
            "recaps or confirms them. Extract only tasks that are clearly different (another action, or the same "
            f"action for another person):\n{listed}\n\n"
        )
    return f"Title: {title}\nChunk {index} of {total}\n\n{known}{text}\n"


def retry_hint(error: str) -> str:
    return f"\n\nYour previous reply was rejected: {error}\nReply again with ONLY the JSON object, no commentary, no code fences."


def bullets_system(source_type: str) -> str:
    return f"""{TASK_BULLETS}
Summarise this chunk of a {_noun(source_type)}. Reply with 3 to 8 plain lines, each starting with "- ".
Use ONLY the text given. No JSON, no headings."""


def condense_system(source_type: str) -> str:
    return f"""{TASK_CONDENSE}
These are notes on consecutive parts of a {_noun(source_type)}. Merge them into one shorter set of notes.
Use ONLY the notes. Lines starting with "?" are open questions or risks noted in that part. Do not add action items.
Reply with ONE JSON object and nothing else:
{_SCHEMA_REDUCE.replace("one paragraph of 4-8 sentences", "3-5 sentences")}"""


def reduce_system(source_type: str) -> str:
    return f"""{TASK_REDUCE}
These are notes on the consecutive parts of a {_noun(source_type)}. Write the executive summary and the top takeaways.
Use ONLY the notes. Lines starting with "?" are open questions or risks noted in that part.
Do not invent facts. Do not list action items; they are handled separately.
Reply with ONE JSON object and nothing else:
{_SCHEMA_REDUCE}"""


def reduce_user(title: str, notes: str) -> str:
    return f"Title: {title}\n\nNotes by part:\n\n{notes}\n"
