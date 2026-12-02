# Project Buddy

Requires Python 3.10+ (Windows 11 target).

## Setup
```
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
copy .env.example .env
ollama pull qwen2.5:3b
ollama create buddy-qwen3b -f ollama
.[dev]"
\Modelfile.buddy-3b
```

## Step 1: benchmark (do this before anything else)
Open your meeting app first (Teams/Zoom/Meet), then:
```
python scripts\benchmark.py --audio sample.wav
```
`sample.wav` can be any ~60 s speech clip (wav/mp3/m4a). The first run downloads
the Whisper model, so run it twice and trust the second run's load time.
Add `--skip-llm` to test only STT.

## Architecture check
```
pytest
lint-imports
```
Run the CLI with `python -m buddy --help` or `buddy --help`. Do not create a root-level
`buddy.py`: it would shadow the `buddy` package and break every import.
