"""Build a standalone, zero-install Windows portable bundle (Lingua-Windows-Portable.zip).

Your friend only needs to unzip and double-click Lingua.exe — no Python installation needed.
Includes the embedded Python runtime, all NLP/TTS/PDF libraries, frontend files, and the
6-language offline SQLite dictionary (without any personal books, bookmarks, or keys).
"""
from __future__ import annotations

import shutil
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD_DIR = ROOT / "_portable_build"
DIST_DIR = ROOT / "_portable_dist"
BUNDLE_DIR = DIST_DIR / "Lingua"
ZIP_PATH = ROOT / "Lingua-Windows-Portable.zip"
ICON_PATH = ROOT / "assets" / "lingua.ico"

FRIEND_README = """Lingua — Polyglot Immersive Book Reader (Portable Windows Edition)
==================================================================

How to run:
1. Extract ALL files from this ZIP into a normal folder (e.g. Desktop\\Lingua).
   (Do not double-click Lingua.exe from inside the ZIP preview.)
2. Double-click Lingua.exe.

What's included:
- Offline dictionaries for 6 languages (Spanish, French, Latin, Chinese, Japanese, Arabic)
- Starter stories in all 6 languages — or drag & drop your own EPUB / PDF books
- Word lookup, conjugations, Latin declensions, active recall, flashcards (Anki export),
  sentence translation, and human-like neural read-along narration

Notes:
- First launch may take 5–10 seconds while Windows unpacks and starts the local engine.
- If Windows SmartScreen asks about an unrecognized app, click "More info" -> "Run anyway".
- Your books, bookmarks, and progress are stored locally inside the `data` folder next to Lingua.exe.
"""


def build_pyinstaller_bundle() -> None:
    pyinstaller = ROOT / ".venv" / "Scripts" / "pyinstaller.exe"
    if not pyinstaller.exists():
        raise FileNotFoundError(f"PyInstaller not found at {pyinstaller}")

    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR, ignore_errors=True)
    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR, ignore_errors=True)

    hidden_imports = [
        "backend",
        "lingua_engine",
        "lingua_engine.arabic",
        "lingua_engine.chinese",
        "lingua_engine.db",
        "lingua_engine.families",
        "lingua_engine.french",
        "lingua_engine.japanese",
        "lingua_engine.latin",
        "lingua_engine.library",
        "lingua_engine.samples",
        "lingua_engine.spanish",
        "lingua_engine.translate",
        "lingua_engine.tts",
        "uvicorn.logging",
        "uvicorn.loops",
        "uvicorn.loops.auto",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols",
        "uvicorn.protocols.http",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.http.h11_impl",
        "uvicorn.protocols.websockets",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan",
        "uvicorn.lifespan.on",
        "python_multipart",
        "multipart",
        "fitz",
        "pymupdf",
        "edge_tts",
        "aiohttp",
        "certifi",
        "tzdata",
        "jieba",
        "pypinyin",
        "fugashi",
        "unidic_lite",
        "jaconv",
        "verbecc",
        "httpx",
        "anyio",
        "starlette",
    ]

    cmd = [
        str(pyinstaller),
        "--noconfirm",
        "--clean",
        "--onedir",
        "--noconsole",
        "--name", "Lingua",
        "--distpath", str(DIST_DIR),
        "--workpath", str(BUILD_DIR),
        "--specpath", str(BUILD_DIR),
        "--paths", str(ROOT),
        "--collect-all", "webview",
        "--collect-all", "verbecc",
        "--collect-all", "unidic_lite",
        "--collect-all", "fugashi",
        "--collect-all", "pymupdf",
        "--collect-data", "jieba",
        "--collect-data", "pypinyin",
        "--collect-data", "certifi",
        "--collect-data", "tzdata",
        "--collect-data", "edge_tts",
    ]
    if ICON_PATH.exists():
        cmd.extend(["--icon", str(ICON_PATH)])
    for mod in hidden_imports:
        cmd.extend(["--hidden-import", mod])
    cmd.append(str(ROOT / "desktop_app.py"))

    print("Building standalone PyInstaller bundle...", flush=True)
    subprocess.run(cmd, cwd=str(ROOT), check=True)


def stage_assets_and_dictionary() -> None:
    if not BUNDLE_DIR.exists():
        raise FileNotFoundError(f"Expected bundle directory at {BUNDLE_DIR}")

    for filename in ("index.html", "styles.css", "DICTIONARY-NOTICE.md", "LICENSE"):
        shutil.copy2(ROOT / filename, BUNDLE_DIR / filename)

    for folder in ("js", "assets"):
        dst = BUNDLE_DIR / folder
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(ROOT / folder, dst)

    data_dst = BUNDLE_DIR / "data"
    data_dst.mkdir(parents=True, exist_ok=True)
    dict_src = ROOT / "data" / "lingua_dict.sqlite3"
    if not dict_src.exists():
        raise FileNotFoundError(f"Offline dictionary missing at {dict_src}. Run build_dictionaries.py first.")
    print(f"Copying offline dictionary ({dict_src.stat().st_size / (1024 * 1024):.1f} MB)...", flush=True)
    shutil.copy2(dict_src, data_dst / "lingua_dict.sqlite3")

    (BUNDLE_DIR / "README.txt").write_text(FRIEND_README, encoding="utf-8")


def create_zip() -> None:
    if ZIP_PATH.exists():
        ZIP_PATH.unlink()
    print(f"Creating {ZIP_PATH.name} (this takes ~15–30 seconds)...", flush=True)
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(BUNDLE_DIR.rglob("*")):
            if file_path.is_file():
                arcname = Path("Lingua") / file_path.relative_to(BUNDLE_DIR)
                zf.write(file_path, arcname)
    size_mb = ZIP_PATH.stat().st_size / (1024 * 1024)
    print(f"Created {ZIP_PATH} ({size_mb:.1f} MB)", flush=True)


def main() -> None:
    build_pyinstaller_bundle()
    stage_assets_and_dictionary()
    create_zip()


if __name__ == "__main__":
    main()
