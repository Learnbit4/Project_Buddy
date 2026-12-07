from __future__ import annotations

from datetime import datetime
from html import escape

from buddy.core.results import ActionItem, AnalysisResult
from buddy.core.schema import Segment
from buddy.services.session_view import SessionView
from buddy.services.sessions import confirm_phrase

_e = escape

_ICONS = {
    "logo": '<path d="M12 2a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z"/><path d="M19 10v1a7 7 0 0 1-14 0v-1"/><path d="M12 18v4"/>',
    "list": '<line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><circle cx="3.5" cy="6" r="1"/><circle cx="3.5" cy="12" r="1"/><circle cx="3.5" cy="18" r="1"/>',
    "mic": '<path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/>',
    "file": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/>',
    "upload": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/>',
    "trash": '<polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>',
    "check": '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/>',
    "alert": '<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
    "info": '<circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/>',
    "search": '<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>',
    "clock": '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
    "download": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>',
    "back": '<line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/>',
    "lock": '<rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    "sun": '<circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/>',
    "refresh": '<polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>',
    "x": '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    "target": '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
    "msg": '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
}


def icon(name: str, cls: str = "") -> str:
    return (f'<svg class="i {cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{_ICONS[name]}</svg>')


def shell(title: str, body: str, token: str, active: str = "", scripts: tuple[str, ...] = ("app.js",),
          recording: bool = False) -> str:
    tags = "".join(f'<script src="/static/{_e(n)}" defer></script>' for n in scripts)
    live = '<span class="live" title="Recording in progress"></span>' if recording else ""
    nav = (f'<a href="/" class="{"active" if active == "sessions" else ""}">{icon("list")}Sessions</a>'
           f'<a href="/record" class="{"active" if active == "record" else ""}">{icon("mic")}Record{live}</a>')
    return (
        '<!doctype html><html lang="en" data-theme="light"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<meta name="buddy-token" content="{_e(token)}"><title>{_e(title)} · Project Buddy</title>'
        '<script src="/static/theme.js"></script><link rel="stylesheet" href="/static/app.css"></head><body>'
        '<div class="app"><aside class="side">'
        f'<a class="brand" href="/"><span class="logo">{icon("logo")}</span>Project Buddy</a>'
        f'<nav class="nav">{nav}</nav>'
        f'<div class="side-foot"><span class="lock">{icon("lock", "sm")}<span>Local only</span></span>'
        f'<button class="icon-btn" id="theme" type="button" aria-label="Switch light or dark theme">{icon("sun", "sm")}</button></div>'
        f'</aside><main class="content">{body}</main></div><div id="toasts" aria-live="polite"></div>{tags}</body></html>'
    )


# ---------- helpers
def _dt(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d %b %Y, %H:%M")
    except (ValueError, TypeError):
        return _e(str(iso or ""))


def _dur(seconds) -> str:
    try:
        s = int(float(seconds))
    except (TypeError, ValueError):
        return "-"
    if s <= 0:
        return "-"
    h, m, sec = s // 3600, s % 3600 // 60, s % 60
    return f"{h}h {m:02d}m" if h else f"{m}m {sec:02d}s" if m else f"{sec}s"


def _chip(status: str, analysis_error: str | None = None) -> str:
    if analysis_error and status != "done":
        return '<span class="chip bad">Analysis failed</span>'
    cls = {"done": "ok", "stopped": "info", "recording": "warn", "running": "warn", "failed": "bad", "cancelled": "warn"}.get(status, "")
    label = {"done": "Analyzed", "stopped": "Ready to analyze"}.get(status, status.capitalize())
    return f'<span class="chip {cls}">{_e(label)}</span>'


def _avatar(owner: str | None) -> str:
    if not owner:
        return '<span class="avatar none">?</span>'
    initials = "".join(w[0] for w in owner.split()[:2]).upper() or "?"
    return f'<span class="avatar a{sum(map(ord, owner)) % 6}">{_e(initials)}</span>'


def _notice(kind: str, ico: str, inner: str) -> str:
    return f'<div class="notice {kind}">{icon(ico)}<div>{inner}</div></div>'


def _list(items: list[str], cls: str = "") -> str:
    if not items:
        return '<p class="muted">None.</p>'
    return f'<ul class="bul {cls}">' + "".join(f"<li>{_e(x)}</li>" for x in items) + "</ul>"


# ---------- sessions
def index_page(metas: list[dict], token: str, recording: bool = False, notices: list[str] | None = None) -> str:
    total = len(metas)
    hours = sum(float(m.get("duration_s") or 0) for m in metas) / 3600
    items = sum(int(m.get("action_items") or 0) for m in metas)
    attention = sum(1 for m in metas if m.get("status") in ("failed", "cancelled") or m.get("analysis_error"))
    head = (f'<div class="page-head"><div><h1>Sessions</h1><p class="sub">Meetings and documents, analyzed on this laptop.</p></div>'
            f'<div class="actions"><a class="btn btn-primary" href="/record">{icon("mic")}Record a meeting</a></div></div>')
    banner = (_notice("warn", "alert", '<b>Recording in progress.</b> <a href="/record">Open the recorder</a>') + "<br>"
              if recording else "")
    stats = (
        '<div class="stats">'
        f'<div class="card stat"><div class="ico">{icon("list")}</div><div><div class="n">{total}</div><div class="l">Sessions</div></div></div>'
        f'<div class="card stat"><div class="ico info">{icon("clock")}</div><div><div class="n">{hours:.1f} h</div><div class="l">Recorded</div></div></div>'
        f'<div class="card stat"><div class="ico ok">{icon("check")}</div><div><div class="n">{items}</div><div class="l">Action items found</div></div></div>'
        f'<div class="card stat"><div class="ico warn">{icon("alert")}</div><div><div class="n">{attention}</div><div class="l">Need attention</div></div></div>'
        "</div>"
    )
    note = ""
    if notices:
        note = _notice("info", "info", "<br>".join(_e(n[:1].upper() + n[1:]) for n in notices))
    upload = f"""<div class="card stack" id="upload-card">
<div class="drop" id="drop"><div class="ico">{icon("upload", "lg")}</div>
<div class="txt"><b>Analyze a document</b><span class="muted">Drop a PDF, Word, Markdown or text file here (up to 25 MB), or choose one.</span></div>
<button class="btn" id="pick" type="button">Choose a file</button>
<input type="file" id="file" accept=".pdf,.docx,.md,.txt" hidden></div>
<div class="upload-opts" id="upload-opts" hidden>
<div class="filebox">{icon("file")}<div class="grow"><div class="name" id="file-name"></div><div class="muted small" id="file-size"></div></div>
<button class="icon-btn" id="upload-clear" type="button" aria-label="Remove file">{icon("x", "sm")}</button></div>
<label class="check"><input type="checkbox" id="include-src"><span>Include the source text in the PDF report</span></label>
{note}
<div class="jobline"><button class="btn btn-primary" id="upload-go" type="button">{icon("target")}Analyze document</button>
<button class="btn" id="up-cancel" type="button" hidden>Cancel</button><div class="progress" hidden><i id="up-bar"></i></div><span class="muted small" id="up-status"></span></div>
</div></div>"""
    if not metas:
        table = (f'<div class="card empty">{icon("mic")}<h3>No sessions yet</h3><p>Record a meeting, or drop a document above.<br>'
                 'You can also record from the terminal with <code>python -m buddy --listen</code>.</p></div>')
    else:
        rows = "".join(_row(m) for m in metas)
        table = (
            '<div class="toolbar"><div class="search">' + icon("search", "sm") +
            '<input id="search" type="search" placeholder="Search sessions" aria-label="Search sessions"></div>'
            '<div class="seg-ctl" role="group" aria-label="Filter by type"><button type="button" data-kind="all" aria-pressed="true">All</button>'
            '<button type="button" data-kind="meeting" aria-pressed="false">Meetings</button>'
            '<button type="button" data-kind="document" aria-pressed="false">Documents</button></div></div>'
            '<div class="card tbl-wrap"><table class="tbl"><thead><tr><th>Title</th><th>Created</th><th>Length</th><th>Status</th>'
            f'<th>Action items</th><th>Report</th></tr></thead><tbody>{rows}</tbody></table>'
            f'<div class="empty" id="no-match" hidden><h3>No matching sessions</h3></div></div>'
        )
    return shell("Sessions", head + banner + stats + upload + "<br>" + table, token, "sessions", recording=recording)


def _row(m: dict) -> str:
    live = m.get("source_type") == "live_meeting"
    sid, title = _e(m["session_id"]), m.get("title") or "(untitled)"
    n = m.get("action_items")
    length = _dur(m.get("duration_s")) if live else f"{int(m.get('segments', 0))} sections"
    return (
        f'<tr class="row" data-type="{"meeting" if live else "document"}" data-title="{_e(title.lower())}">'
        f'<td><div class="title-cell"><span class="type-ico {"" if live else "doc"}">{icon("mic" if live else "file")}</span>'
        f'<a href="/s/{sid}">{_e(title)}</a></div></td><td class="muted">{_dt(m.get("created_at", ""))}</td>'
        f'<td class="muted num">{_e(length)}</td><td>{_chip(str(m.get("status", "?")), m.get("analysis_error"))}</td>'
        f'<td class="num">{"-" if n is None else n}</td>'
        f'<td>{"Yes" if m.get("has_report") else "-"}</td></tr>'
    )


# ---------- one session
def _items_table(items: list[ActionItem]) -> str:
    if not items:
        return '<p class="muted">No action items were found.</p>'
    rows = "".join(
        f'<tr><td class="task">{_e(i.task)}</td><td><div class="owner">{_avatar(i.owner)}{_e(i.owner or "Unassigned")}</div></td>'
        f'<td>{_e(i.deadline_or_context or "-")}</td>'
        f'<td><span class="ts">{_e(i.timestamp or "?")}</span> '
        f'<span class="chip {"ok" if i.verified else "bad"}">{"Verified" if i.verified else "Unverified"}</span></td></tr>'
        for i in items
    )
    note = ""
    if any(not i.verified for i in items):
        note = '<p class="muted small mt">Unverified: the supporting quote was not found in the source text. Check these by hand.</p>'
    return ('<div class="tbl-wrap"><table class="tbl"><thead><tr><th>Task</th><th>Owner</th><th>When</th><th>Source</th></tr></thead>'
            f"<tbody>{rows}</tbody></table></div>{note}")


def _overview(r: AnalysisResult) -> str:
    verified = sum(1 for i in r.action_items if i.verified)
    stats = (
        '<div class="stats">'
        f'<div class="card stat"><div class="ico ok">{icon("check")}</div><div><div class="n">{len(r.action_items)}</div><div class="l">Action items ({verified} verified)</div></div></div>'
        f'<div class="card stat"><div class="ico">{icon("list")}</div><div><div class="n">{len(r.key_takeaways)}</div><div class="l">Key takeaways</div></div></div>'
        f'<div class="card stat"><div class="ico warn">{icon("alert")}</div><div><div class="n">{len(r.open_questions_or_risks)}</div><div class="l">Open questions and risks</div></div></div>'
        "</div>"
    )
    warn = ""
    if r.warnings:
        warn = _notice("warn", "alert", "<b>Check this analysis</b><ul>" + "".join(f"<li>{_e(w)}</li>" for w in r.warnings) + "</ul>") + "<br>"
    summary = f'<div class="card"><div class="card-head">{icon("msg")}<h2>Summary</h2></div><p class="summary">{_e(r.executive_summary)}</p></div>'
    items = (f'<div class="card"><div class="card-head">{icon("check")}<h2>Action items</h2>'
             f'<span class="chip plain count">{len(r.action_items)}</span></div>{_items_table(r.action_items)}</div>')
    takeaways = f'<div class="card"><div class="card-head">{icon("list")}<h2>Key takeaways</h2></div>{_list(r.key_takeaways)}</div>'
    risks = (f'<div class="card"><div class="card-head">{icon("alert")}<h2>Open questions and risks</h2></div>'
             f'{_list(r.open_questions_or_risks, "risk")}</div>')
    return warn + stats + f'<div class="stack">{summary}{items}<div class="grid-eq">{takeaways}{risks}</div></div>'


def _transcript(segments: list[Segment], live: bool) -> str:
    if not segments:
        return '<div class="card empty"><h3>The transcript is empty</h3></div>'

    def who(s: str) -> str:
        return "who-you" if s == "You" else "who-remote" if s == "Remote" else "who-other"

    lines = "".join(
        f'<div class="line"><span class="ts">{_e(s.timestamp)}</span><span class="who {who(s.speaker_or_section)}">{_e(s.speaker_or_section)}</span>'
        f"<p>{_e(s.text)}</p></div>" for s in segments
    )
    return (f'<div class="card"><div class="tx-tools"><div class="search">{icon("search", "sm")}'
            f'<input id="tx-search" type="search" placeholder="Search the {"transcript" if live else "text"}" aria-label="Search"></div>'
            f'<span class="muted small" id="tx-count">{len(segments)} lines</span></div><div id="tx">{lines}</div></div>')


def session_page(view: SessionView, notices: list[str], token: str, recording: bool = False) -> str:
    meta = view.meta
    sid, live = _e(meta["session_id"]), meta.get("source_type") == "live_meeting"
    title = meta.get("title") or "(untitled)"
    n_seg = int(meta.get("segments", 0))
    head = (
        f'<a class="crumb" href="/">{icon("back", "sm")}Sessions</a>'
        f'<div class="page-head"><div><h1>{_e(title)}</h1><p class="sub">'
        f'<span class="chip plain info">{"Meeting" if live else "Document"}</span> &nbsp;{_chip(str(meta.get("status", "?")), meta.get("analysis_error"))} &nbsp;'
        f'<span class="muted">{_dt(meta.get("created_at", ""))} UTC · {n_seg} {"lines" if live else "sections"}'
        f'{" · " + _dur(meta.get("duration_s")) if live and _dur(meta.get("duration_s")) != "-" else ""}</span></p></div>'
        f'<div class="actions">'
        f'<button class="btn btn-primary" id="analyze" data-session="{sid}" data-transcript="{1 if live else 0}"{"" if n_seg else " disabled"}>'
        f'{icon("refresh")}{"Re-analyze" if view.result else "Analyze"}</button>'
        + (f'<a class="btn" href="/s/{sid}/report.pdf" target="_blank" rel="noopener">{icon("download")}PDF report</a>' if view.report_path else "")
        + f'<button class="btn btn-ghost" id="delete" type="button">{icon("trash")}Delete</button></div></div>'
    )
    job = (f'<div class="jobline mb"><button class="btn btn-sm" id="job-cancel" type="button" hidden>Cancel</button>'
           '<div class="progress" hidden><i id="job-bar"></i></div><span class="muted small" id="job-status"></span></div>'
           f'<div id="job-error" hidden>{_notice("bad", "alert", "<span></span>")}</div>')
    notes = ""
    for key, label in (("error", "Error"), ("analysis_error", "The last analysis failed")):
        if meta.get(key):
            notes += _notice("bad", "alert", f"<b>{label}:</b> {_e(str(meta[key]))}") + "<br>"
    if notices:
        notes += _notice("info", "info", "<b>Before you analyze</b><br>" + "<br>".join(_e(n[:1].upper() + n[1:]) for n in notices)) + "<br>"
    tabs = (f'<div class="tabs" role="tablist"><button class="tab" role="tab" data-panel="p-overview" aria-selected="true">Overview</button>'
            f'<button class="tab" role="tab" data-panel="p-transcript" aria-selected="false">{"Transcript" if live else "Source text"}'
            f' <span class="chip plain">{n_seg}</span></button></div>')
    overview = (_overview(view.result) if view.result else
                f'<div class="card empty">{icon("target")}<h3>Not analyzed yet</h3><p>Click <b>Analyze</b> to get a summary, action items and a PDF report.</p></div>')
    body = (head + job + notes + tabs + f'<section class="panel" id="p-overview">{overview}</section>'
            f'<section class="panel" id="p-transcript" hidden>{_transcript(view.segments, live)}</section>')
    phrase = confirm_phrase(meta)
    body += (
        f'<dialog id="del-dialog" data-session="{sid}" data-phrase="{_e(phrase)}"><div class="dlg">'
        f'<div class="ico">{icon("trash", "lg")}</div><h3>Delete this session?</h3>'
        '<p class="muted">This permanently deletes the transcript, the analysis and the PDF report from this laptop. It cannot be undone.</p>'
        f'<p>To confirm, type <span class="phrase">{_e(phrase)}</span></p>'
        '<input id="del-input" autocomplete="off" spellcheck="false" aria-label="Type the title to confirm">'
        '<div class="dlg-actions"><button class="btn" id="del-cancel" type="button">Cancel</button>'
        '<button class="btn btn-danger" id="del-go" type="button" disabled>Delete permanently</button></div></div></dialog>'
    )
    return shell(title, body, token, "sessions", recording=recording)


# ---------- record
def record_page(consent: str, token: str, recording: bool = False) -> str:
    paras: list[str] = []
    for line in consent.split("\n"):  # the text is hard-wrapped for terminals: rejoin lines that continue a sentence
        if paras and not paras[-1].rstrip().endswith((".", ":", "?")):
            paras[-1] += " " + line
        else:
            paras.append(line)
    consent_html = "".join(f"<p>{_e(p)}</p>" for p in paras)
    body = f"""<div class="page-head"><div><h1>Record a meeting</h1><p class="sub">Captures what you hear and what you say, and transcribes it live.</p></div></div>
<div class="rec-grid"><div class="stack">
<div class="card" id="setup"><div class="card-head">{icon("mic")}<h2>New recording</h2></div>
{_notice("warn", "alert", consent_html)}
<div class="form-row"><label class="check"><input type="checkbox" id="consent"><span>Everyone on the call knows it is being recorded and transcribed.</span></label></div>
<div class="form-row"><label class="lbl" for="title">Title</label><input id="title" maxlength="120" placeholder="Weekly sync" autocomplete="off"></div>
<div class="form-row"><label class="check"><input type="checkbox" id="after"><span>Analyze automatically when I stop</span></label></div>
<button class="btn btn-primary" id="start" type="button" disabled>{icon("mic")}Start recording</button></div>
<div class="card" id="running" hidden>
<div class="rec-state" id="rec-state"><span class="rec-dot"></span><b id="rec-label">Recording</b></div>
<div class="timer" id="timer">00:00:00</div>
<div class="meter-row"><span>Remote</span><div class="meter"><i id="remote-bar"></i></div><span class="muted small" id="remote-db"></span></div>
<div class="meter-row"><span>You</span><div class="meter"><i id="you-bar"></i></div><span class="muted small" id="you-db"></span></div>
<p class="muted small" id="lag"></p><br>
<div class="actions"><button class="btn btn-danger" id="stop" type="button">{icon("stop", "sm")}Stop recording</button>
<button class="btn" id="skip" type="button" hidden>Skip the rest of the transcription</button></div></div>
<div id="errors" hidden>{_notice("bad", "alert", "<span></span>")}</div>
<div class="card" id="done" hidden></div>
<div class="card"><div class="card-head">{icon("info")}<h2>Audio devices</h2></div><div class="devices" id="devices"><span class="muted">Checking...</span></div></div>
</div>
<div class="card"><div class="card-head">{icon("msg")}<h2>Live transcript</h2><span class="muted small count" id="count"></span></div>
<div class="live-feed" id="lines" data-empty="1"><p class="muted">Nothing yet. Text appears about 10 to 25 seconds after it is spoken.</p></div></div></div>"""
    return shell("Record", body, token, "record", scripts=("record.js", "app.js"), recording=recording)
