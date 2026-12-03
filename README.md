# Project Buddy

Local-first notes and meeting analyzer. Requires Python 3.10+ (Windows 11 target).

## Setup
```
python -m venv .venv
.venv\Scripts\activate
python -m pip install -e ".[dev,docs,pdf,analysis,audio]"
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
