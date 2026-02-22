# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Shadowing is a personal English shadow reading practice web app. Users import English articles (from URLs or pasted text), the app generates sentence-level TTS audio with timing data, and users practice speaking along with the audio. Includes vocabulary lookup/notebook and practice session tracking.

**Language/Framework:** Python 3.10+ / FastAPI with Jinja2 templates and vanilla JS frontend.
**UI language:** All comments, labels, and UI text are in Simplified Chinese.

## Commands

```bash
# Install dependencies (uses uv package manager)
uv sync

# Run dev server (port 8800, auto-reload)
uvicorn web.main:app --host 0.0.0.0 --port 8800 --reload

# Lint
ruff check web/
ruff format --check web/

# Auto-fix lint issues
ruff check --fix web/
ruff format web/
```

No test suite exists in this project.

## Code Style

Configured via `[tool.ruff]` in `pyproject.toml`:
- Line length: 120
- Indent: tabs
- Quotes: single
- Auto-fix enabled

## Architecture

```
web/
├── main.py              # FastAPI app entry, lifespan (DB init), mounts static/audio dirs
├── config.py            # Paths, TTS voices, env-based settings (HOST, PORT, TTS_VOICE)
├── database.py          # SQLModel models (Article, WordBook, PracticeLog) + engine/session
├── article_service.py   # URL scraping (readability-lxml + BeautifulSoup), text cleaning
├── tts_service.py       # Edge TTS audio generation, sentence boundary/timing extraction
├── routes/
│   ├── pages.py         # HTML page routes (/, /add, /practice/{id}, /wordbook)
│   ├── articles.py      # Article CRUD API (/api/articles/*)
│   ├── practice.py      # Practice logging + sentence fetching (/api/practice/*)
│   └── words.py         # Dictionary lookup + vocabulary management (/api/words/*)
└── templates/           # Jinja2 templates (base.html, index, add, practice, wordbook)

data/
├── shadowing.db         # SQLite database
└── audio/               # Generated MP3 files (named by MD5 hash of content+voice)
```

### Key data flow: Article import

1. User submits URL or raw text → `articles.py` route handler
2. URL extraction via `readability-lxml` with fallback strategies in `article_service.py`
3. Text cleaned for TTS (e.g., citation markers like `[1]` removed)
4. `tts_service.py` streams Edge TTS, captures sentence boundary events to build timing JSON
5. Audio saved as MP3 with content-hash filename; article + sentence timing stored in DB

### Key data flow: Practice session

1. Practice page loads article + sentences JSON with start/end timestamps
2. Frontend JS syncs audio playback with sentence highlighting
3. Word clicks trigger dictionary lookup via free API (`api.dictionaryapi.dev`)
4. On page unload, `navigator.sendBeacon()` sends practice duration/sentence count

### Database

SQLite via SQLModel. Three tables: `articles`, `wordbook`, `practice_logs`. Schema is auto-created on startup via `init_db()`. Session dependency: `get_session()` generator.

### Frontend

Vanilla JS + Tailwind CSS (CDN) + Remix Icon (CDN). No build step. All JS is inline in Jinja2 templates. The practice page has the most complex JS: audio player state, sentence sync, AB looping, speed control, keyboard shortcuts (Space, arrows, R, L, Esc).

## Deployment

### Proxy configuration

服务器通过 sing-box（`127.0.0.1:1080`）转发流量到海外 VPS。httpx 抓取外网 URL 和 Edge TTS 连接都依赖此代理。

代理变量通过 `.env` 文件管理，systemd service 用 `EnvironmentFile=/root/pjk/shadowing/.env` 加载。`.env` 内容：

```
http_proxy=http://127.0.0.1:1080
https_proxy=http://127.0.0.1:1080
HTTP_PROXY=http://127.0.0.1:1080
HTTPS_PROXY=http://127.0.0.1:1080
NO_PROXY=localhost,127.0.0.1
```

大小写都设是因为 httpx 读小写，部分库读大写。

### systemd service

Service 文件位于 `/etc/systemd/system/shadowing.service`，监听 `127.0.0.1:8800`。常用操作：

```bash
sudo systemctl restart shadowing
sudo systemctl status shadowing
journalctl -u shadowing -f
```
