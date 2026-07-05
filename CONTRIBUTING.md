# Contributing

This repository is a self-hosted fork of Gitingest with Repomix advanced packing and a Simplified Chinese UI.

## Development Setup

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .\.venv\Scripts\Activate.ps1

pip install -e ".[dev,server]"
pre-commit install
```

Install Repomix only if you need to test advanced pack options:

```bash
npm install -g repomix
```

## Local Checks

```bash
pytest
pre-commit run --all-files
```

Run the web server:

```bash
uvicorn server.main:app --reload --app-dir src
```

Open <http://127.0.0.1:8000> and check <http://127.0.0.1:8000/health>.

## Pull Requests

- Keep changes focused and explain the user-visible behavior.
- Add or update tests when behavior changes.
- Do not commit `.env`, logs, cache directories, `digest.txt`, or generated test dumps.
- For Chinese UI copy, edit `src/server/ui_strings_zh.py` instead of hardcoding strings in templates.
- For Repomix ignore patterns, use `format_ignore_patterns_for_repomix()` before calling Repomix.
