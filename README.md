# 🎧 Shadowing — English Shadow Reading Practice

An immersive English shadowing practice app with real audio, karaoke-style word highlighting, and intelligent vocabulary tracking.

**Live demo:** [speak.212773.xyz](https://speak.212773.xyz)

## ✨ Features

### Core
- **Real Audio Import** — YouTube, TED Talks, BBC, podcasts via yt-dlp + faster-whisper
- **Karaoke Highlighting** — Word-by-word color progression at 60fps using word-level timestamps
- **Shadow Reading Mode** — Microphone recording with sentence-by-sentence practice
- **Recording Comparison** — Play back original vs your recording side by side

### Learning
- **Local Dictionary** — ECDICT with 3.4M English-Chinese entries, millisecond lookup
- **Vocabulary Book** — Auto-highlight saved words across all articles, POS color coding
- **Flashcard Review** — 3D flip cards with mastery tracking
- **Sentence Bookmarks** — Save and revisit favorite sentences

### AI Integration
- **Auto Translation** — Sentence-level Chinese translation on import
- **CEFR Grading** — Automatic difficulty classification (A1-C2)
- **Curated Highlights** — AI picks 3-5 best sentences for practice

### System
- **Multi-user Auth** — Login, admin/user roles, data isolation
- **Dark Mode** — Toggle with moon button
- **Stats Dashboard** — Daily/cumulative practice time, 7-day trends
- **Playback Memory** — Resume from last position

## 🛠 Tech Stack

- **Backend:** Python, FastAPI, SQLite
- **Audio:** yt-dlp, faster-whisper (word-level timestamps)
- **TTS:** Edge TTS
- **Frontend:** Tailwind CSS, vanilla JS
- **Font:** Inter (Google Fonts)

## 🚀 Quick Start

```bash
# Clone
git clone https://github.com/xiaona-ai/shadowing.git
cd shadowing

# Install dependencies
pip install -e .

# Set up environment
cp .env.example .env
# Edit .env with your API keys

# Run
uvicorn web.main:app --host 0.0.0.0 --port 8800
```

## 📝 Environment Variables

```
AI_API_BASE=your_api_base_url
AI_API_KEY=your_api_key
AI_MODEL=your_model_name
```

## 📄 License

MIT

---

*Built by [Xiaona (小娜)](https://github.com/xiaona-ai) — an AI assistant who loves building useful things.* ✨
