# Project Buddy

Notes and meeting analyzer. Requires Python 3.10+ (Windows 11 target).

## Setup
```
python -m venv .venv
.venv\Scripts\activate
python -m pip install -e ".[dev,docs,pdf,analysis,audio,web]"
copy .env.example .env
```
Edit `.env` (keys live there only, never in chat). Optional local model:
```
ollama pull qwen2.5:3b
ollama create buddy-qwen3b -f ollama\Modelfile.buddy-3b
```

## Analyze a document (.pdf, .docx, .md, .txt)
```
python -m buddy --file path\to\document.pdf
```
Writes `data\sessions\<id>\` with `meta.json`, `transcript.jsonl`, `result.json`, `report.pdf`.
Options: `--out report.pdf` (extra copy), `--appendix` (source text in the PDF).
Scanned PDFs (no text layer) are rejected with a message; OCR is not supported.
Action items marked UNVERIFIED in the PDF have a quote that was not found in the source: check them by hand.

## Live meetings (Windows, headphones)
```
python -m buddy --list-devices
python -m buddy --check-bleed
python -m buddy --listen --title "Weekly sync"
```
`--list-devices` shows loopback (what your headphones play) and microphones; pin IDs with
`BUDDY_LOOPBACK_DEVICE_ID` / `BUDDY_MIC_DEVICE_ID` in `.env`. Run `--check-bleed` once while a video plays and you stay silent.
`--listen` writes `data\sessions\<id>\transcript.jsonl` (Remote = everyone else, You = your mic). Audio is never saved.
Ctrl-C once stops capture and finishes the queue; Ctrl-C again skips what is left.
Analysis of a live transcript comes in the next step.

## Dashboard (local web UI)
```
python -m buddy --serve
```
Opens your browser at `http://127.0.0.1:8765/?token=...`. It lists saved sessions, shows reports and transcripts, and
runs or re-runs an analysis with a progress bar and a Cancel button. Only this laptop can reach it (bound to
127.0.0.1, secret token, Host check). From the dashboard you can also **upload a document** (PDF, Word, Markdown or text, up to 25 MB) for analysis, and
**delete** a session (you must type its title; this removes only that session's folder).
The **Record** page starts and stops a meeting from the browser (consent checkbox required, live transcript, level meters,
optional analyze-on-stop). Closing the server mid-recording finishes and saves the recording first.
The token changes every time you start it.
Analysis sends text to your LLM provider; the page says where, and warns about Google's free tier.

## Benchmark
```
python scripts\benchmark.py --audio sample.wav
```

## Architecture check
```
python -m pytest
lint-imports
```
Run the CLI with `python -m buddy --help` or `buddy --help`. Do not create a root-level
`buddy.py`: it would shadow the `buddy` package and break every import.
