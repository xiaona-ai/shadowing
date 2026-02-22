# Repository Guidelines

## Project Structure & Module Organization
- `web/` contains the FastAPI app, services, and route handlers.
- `web/templates/` holds Jinja2 templates with inline JS for the UI.
- `data/` stores the SQLite DB (`shadowing.db`) and generated audio files in `data/audio/`.
- Top-level scripts like `backfill_ai.py` and `backfill_fix.py` are one-off utilities.

## Build, Test, and Development Commands
- `uv sync`: install dependencies using the uv package manager.
- `uvicorn web.main:app --host 0.0.0.0 --port 8800 --reload`: run the dev server.
- `ruff check web/` and `ruff format --check web/`: lint/format checks.
- `ruff check --fix web/` and `ruff format web/`: auto-fix lint/format issues.

## Coding Style & Naming Conventions
- Python formatting is enforced by Ruff: line length 120, tabs for indentation, single quotes.
- Keep UI text and comments in Simplified Chinese (project convention).
- Prefer descriptive module names under `web/` (e.g., `article_service.py`, `tts_service.py`).

## Testing Guidelines
- No automated test suite is currently configured.
- When adding tests, document the framework and add a clear `pytest` (or equivalent) command here.

## Commit & Pull Request Guidelines
- Recent commits mix Conventional Commits (e.g., `feat: ...`, `docs: ...`) with plain messages.
- Prefer Conventional Commits going forward for clarity and tooling friendliness.
- PRs should include: a concise description, linked issue (if any), and screenshots for UI changes.

## Configuration & Environment Notes
- The app relies on `.env` for proxy settings in some deployments; keep secrets out of Git.
- Database is SQLite via SQLModel and auto-creates tables on app startup.
