# Lingua

A self-hosted immersive book reader for language learners supporting **Spanish, French, Latin, Chinese (Mandarin), Japanese, and Arabic** EPUBs, PDFs, and pasted passages.

Runs locally with a FastAPI backend, offline SQLite dictionaries (616,000+ entries), and a zero-build ES module frontend.

## Features

- **Offline SQLite Dictionaries (`build_dictionaries.py`)**
  - **Spanish (`es`):** Wiktionary headwords & inflected forms (`doozan/spanish_data`) + 9-tense Verbecc conjugator.
  - **French (`fr`):** FreeDict `fra-eng` + elision-aware tokenizer (`l'`, `d'`, `qu'`) + 9-tense Verbecc conjugator.
  - **Latin (`la`):** Whitaker's Words `DICTLINE.GEN` + FreeDict `lat-eng`, enclitic stripping (`-que`, `-ne`, `-ve`), Conjugations 1–4 + `sum/esse`, and Declensions 1–5 (6 cases × Singular/Plural).
  - **Chinese (`zh`):** CC-CEDICT (Simplified & Traditional), `jieba` word segmentation, Pinyin + tone coloring, and character breakdowns.
  - **Japanese (`ja`):** JMdict, `fugashi`/UniDic morphological tokenization, Furigana (`Off` / `Unknown` / `All`), and step-by-step verb/adjective de-inflection.
  - **Arabic (`ar`):** Buckwalter AraMorph + FreeDict `ara-eng`, RTL typography, clitic peeling, trilateral root detection, and Form I–X conjugation tables.
- **Library & Reader**
  - Persistent SQLite bookshelf with EPUB and PDF upload, cover extraction, reading progress, Table of Contents, and bookmarks.
  - Click any word for definitions, frequency stars, idioms, word families (Kanji / Hanzi / Arabic root / Romance & Latin stems), and conjugations/declensions.
  - Repeat-click **Active Recall** prompts before revealing previously encountered words.
  - On-demand sentence and phrase translation (cached in SQLite) plus optional OpenAI / Gemini contextual grammar explanations (also cached).
  - Neural read-along narration (`edge-tts`) with selectable voices per language, speed control, and local MP3 caching.
- **Vocabulary & Spaced Repetition**
  - 4-state word tracking (`New` / `Learning` / `Known` / `Ignored`), **Mark Page Known**, book readiness scores, and per-language vocabulary milestones.
  - Sentence-mined flashcards with built-in SM-2 review and Anki TSV export.

## Quick Start

### Prerequisites
- Python 3.11+

### Setup

```bash
python -m venv .venv

# Windows (PowerShell)
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python build_dictionaries.py
.venv\Scripts\python -m uvicorn backend:app --host 127.0.0.1 --port 8765

# macOS / Linux
source .venv/bin/activate
pip install -r requirements.txt
python build_dictionaries.py
uvicorn backend:app --host 127.0.0.1 --port 8765
```

Open `http://127.0.0.1:8765/`.

To build only specific dictionaries (faster setup):

```bash
python build_dictionaries.py es fr la
```

### Windows Helpers
- `Start Lingua.bat` / `Stop Lingua.bat` — start or stop the local server and open your browser.
- `python build_exe.py` — optional PyInstaller + WebView2 desktop launcher (`Lingua.exe`).

## Optional AI Grammar Coach

Lingua works without any API keys. To enable contextual AI grammar explanations, set an environment variable (see `.env.example`) or enter a key in **Settings (⚙)**:

```bash
OPENAI_API_KEY=...
# or
GEMINI_API_KEY=...
```

All AI responses are cached in `data/lingua_cache.sqlite3` so revisiting the same word and sentence reuses zero tokens.

## Project Structure

```text
backend.py              FastAPI server and REST API
build_dictionaries.py   Downloads and builds data/lingua_dict.sqlite3
desktop_app.py          Optional WebView2 desktop wrapper
index.html              Single-page shell
styles.css              Editorial themes (Paper, Sepia, Dark, Midnight)
js/                     Zero-build ES module frontend
  app.js                Bootstrap, navigation, settings, keyboard shortcuts
  api.js                Backend HTTP client
  reader.js             EPUB/PDF/story rendering, audio read-along, bookmarks
  popover.js            Word & selection popovers, active recall
  grammar.js            Conjugation/declension matrices & drill lab
  library.js            Bookshelf grid and file upload
  srs.js                Word bank, SM-2 review, Anki TSV export
  dashboard.js          Immersion milestones and reading activity
  state.js              Client state and TTS audio playback
lingua_engine/          Language engines, SQLite stores, TTS, and translation
```

## Attribution & License

- Application code is licensed under the [MIT License](LICENSE).
- Dictionary datasets are downloaded from third-party open-source projects at setup time; see [DICTIONARY-NOTICE.md](DICTIONARY-NOTICE.md) for dataset attribution and licenses.
