"""Persistent SQLite bookshelf library, PDF/EPUB storage, cover extraction, reading progress, and bookmarks."""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sqlite3
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .arabic import scan_arabic
from .chinese import scan_chinese
from .db import get_app_root
from .french import scan_french
from .japanese import scan_japanese
from .latin import scan_latin
from .samples import SAMPLES
from .spanish import scan_spanish

ROOT = get_app_root()
DATA_DIR = ROOT / "data"
BOOKS_DIR = DATA_DIR / "books"
COVERS_DIR = DATA_DIR / "covers"
LIBRARY_DB_PATH = Path(os.environ.get("LINGUA_LIBRARY_DB_PATH", str(DATA_DIR / "lingua_library.sqlite3")))

# Rich editorial cover accent palettes for books without an embedded cover image
COVER_THEMES = {
    "es": ("#2f523b", "#4e7a5a", "#e8dfc8"),
    "fr": ("#293f66", "#46689e", "#eceff5"),
    "la": ("#6b2832", "#98404d", "#f5e7d3"),
    "zh": ("#7b2d26", "#a84438", "#f4e6d2"),
    "ja": ("#273b59", "#44628c", "#e6ecf4"),
    "ar": ("#6b4b2a", "#9c7040", "#f4ead9"),
}

_lib_initialized = False


def _ensure_dirs() -> None:
    BOOKS_DIR.mkdir(parents=True, exist_ok=True)
    COVERS_DIR.mkdir(parents=True, exist_ok=True)


def _connect() -> sqlite3.Connection:
    global _lib_initialized
    _ensure_dirs()
    conn = sqlite3.connect(LIBRARY_DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    if not _lib_initialized:
        conn.executescript(
            """
            PRAGMA journal_mode = WAL;
            PRAGMA foreign_keys = ON;
            CREATE TABLE IF NOT EXISTS books (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                author TEXT NOT NULL DEFAULT '',
                lang TEXT NOT NULL,
                format TEXT NOT NULL,
                level TEXT NOT NULL DEFAULT '',
                filename TEXT NOT NULL DEFAULT '',
                file_path TEXT NOT NULL DEFAULT '',
                cover_path TEXT NOT NULL DEFAULT '',
                text_content TEXT NOT NULL DEFAULT '',
                total_pages INTEGER NOT NULL DEFAULT 1,
                current_page INTEGER NOT NULL DEFAULT 1,
                last_cfi TEXT NOT NULL DEFAULT '',
                progress_pct REAL NOT NULL DEFAULT 0.0,
                last_opened_at INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bookmarks (
                id TEXT PRIMARY KEY,
                book_id TEXT NOT NULL REFERENCES books(id) ON DELETE CASCADE,
                label TEXT NOT NULL,
                page_num INTEGER NOT NULL DEFAULT 1,
                cfi TEXT NOT NULL DEFAULT '',
                excerpt TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reading_activity (
                day TEXT PRIMARY KEY,
                pages_read INTEGER NOT NULL DEFAULT 0,
                lookups INTEGER NOT NULL DEFAULT 0,
                words_read INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS library_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS book_lemmas (
                book_id TEXT PRIMARY KEY REFERENCES books(id) ON DELETE CASCADE,
                lemmas_json TEXT NOT NULL,
                unique_count INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS encounters (
                lang TEXT NOT NULL,
                lemma TEXT NOT NULL,
                count INTEGER NOT NULL DEFAULT 1,
                last_seen_at INTEGER NOT NULL,
                PRIMARY KEY (lang, lemma)
            );
            CREATE TABLE IF NOT EXISTS known_words (
                lang TEXT NOT NULL,
                lemma TEXT NOT NULL,
                marked_at INTEGER NOT NULL,
                PRIMARY KEY (lang, lemma)
            );
            CREATE INDEX IF NOT EXISTS idx_bookmarks_book ON bookmarks(book_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_encounters_lang ON encounters(lang);
            CREATE INDEX IF NOT EXISTS idx_known_lang ON known_words(lang);
            """
        )
        # Safe migration for existing DBs lacking words_read column
        cols = {r[1] for r in conn.execute("PRAGMA table_info(reading_activity)").fetchall()}
        if "words_read" not in cols:
            conn.execute("ALTER TABLE reading_activity ADD COLUMN words_read INTEGER NOT NULL DEFAULT 0")
        conn.commit()
        seeded = conn.execute("SELECT value FROM library_meta WHERE key = 'samples_seeded'").fetchone()
        if not seeded:
            _seed_samples(conn)
            conn.execute("INSERT OR REPLACE INTO library_meta (key, value) VALUES ('samples_seeded', '1')")
            conn.commit()
        _lib_initialized = True
    return conn


@contextmanager
def library_db():
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _seed_samples(conn: sqlite3.Connection) -> None:
    now = int(time.time())
    for idx, s in enumerate(SAMPLES):
        exists = conn.execute("SELECT 1 FROM books WHERE id = ?", (s["id"],)).fetchone()
        if not exists:
            conn.execute(
                """
                INSERT INTO books (id, title, author, lang, format, level, text_content, total_pages, current_page, progress_pct, last_opened_at, created_at)
                VALUES (?, ?, ?, ?, 'story', ?, ?, 1, 1, 0.0, 0, ?)
                """,
                (s["id"], s["title"], s["author"], s["lang"], s.get("level", ""), s["text"], now - idx * 10),
            )
    conn.commit()


def _readiness_meta(pct: float) -> tuple[str, str]:
    if pct >= 95:
        return "Comfort Read", "comfort"
    if pct >= 82:
        return "i+1 Sweet Spot", "sweet"
    if pct >= 60:
        return "Stretch Read", "stretch"
    return "Intensive", "intensive"


def _serialize_book(
    row: sqlite3.Row,
    bm_count: int = 0,
    unique_words: int = 0,
    seen_before: int = 0,
    known_count: int = 0,
    scanned: bool = False,
) -> dict[str, Any]:
    has_cover = bool(row["cover_path"]) and Path(row["cover_path"]).exists()
    palette = COVER_THEMES.get(row["lang"], COVER_THEMES["es"])
    if scanned and unique_words > 0:
        familiar = known_count + 0.45 * max(0, seen_before - known_count)
        readiness_pct = round(min(100.0, (familiar / unique_words) * 100.0), 1)
    else:
        readiness_pct = 0.0
    r_label, r_tier = _readiness_meta(readiness_pct)
    return {
        "id": row["id"],
        "title": row["title"],
        "author": row["author"],
        "lang": row["lang"],
        "format": row["format"],
        "level": row["level"],
        "filename": row["filename"],
        "hasCover": has_cover,
        "coverUrl": f"/api/library/{row['id']}/cover" if has_cover else "",
        "palette": list(palette),
        "totalPages": int(row["total_pages"] or 1),
        "currentPage": int(row["current_page"] or 1),
        "lastCfi": row["last_cfi"] or "",
        "progressPct": round(float(row["progress_pct"] or 0.0), 1),
        "lastOpenedAt": int(row["last_opened_at"] or 0),
        "createdAt": int(row["created_at"] or 0),
        "bookmarkCount": bm_count,
        "uniqueWords": unique_words,
        "seenBefore": seen_before,
        "knownCount": known_count,
        "readinessPct": readiness_pct,
        "readinessLabel": r_label,
        "readinessTier": r_tier,
        "scanned": scanned,
    }


def _compute_streak(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = conn.execute("SELECT day, pages_read FROM reading_activity ORDER BY day DESC LIMIT 90").fetchall()
    active_days = {r["day"] for r in rows}
    today = date.today()
    streak = 0
    cursor = today
    if cursor.isoformat() not in active_days:
        cursor = today - timedelta(days=1)
    while cursor.isoformat() in active_days:
        streak += 1
        cursor -= timedelta(days=1)
    total_pages = sum(int(r["pages_read"] or 0) for r in rows)
    return {"streakDays": streak, "activeDays": len(active_days), "recentPages": total_pages}


def _load_encounter_sets(conn: sqlite3.Connection) -> dict[str, set[str]]:
    sets: dict[str, set[str]] = {"es": set(), "fr": set(), "la": set(), "zh": set(), "ja": set(), "ar": set()}
    for r in conn.execute("SELECT lang, lemma FROM encounters WHERE count > 0").fetchall():
        sets.setdefault(r["lang"], set()).add(r["lemma"])
    return sets


def _load_known_sets(conn: sqlite3.Connection) -> dict[str, set[str]]:
    sets: dict[str, set[str]] = {"es": set(), "fr": set(), "la": set(), "zh": set(), "ja": set(), "ar": set()}
    for r in conn.execute("SELECT lang, lemma FROM known_words").fetchall():
        sets.setdefault(r["lang"], set()).add(r["lemma"])
    return sets


def list_books(lang: str | None = None) -> dict[str, Any]:
    with library_db() as conn:
        bm_rows = conn.execute("SELECT book_id, COUNT(*) AS cnt FROM bookmarks GROUP BY book_id").fetchall()
        bm_counts = {r["book_id"]: int(r["cnt"]) for r in bm_rows}
        lemma_rows = conn.execute("SELECT book_id, lemmas_json, unique_count FROM book_lemmas").fetchall()
        lemma_map = {r["book_id"]: (r["lemmas_json"], int(r["unique_count"])) for r in lemma_rows}
        enc_sets = _load_encounter_sets(conn)
        known_sets = _load_known_sets(conn)

        if lang and lang != "all":
            rows = conn.execute(
                "SELECT * FROM books WHERE lang = ? ORDER BY last_opened_at DESC, created_at DESC",
                (lang,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM books ORDER BY last_opened_at DESC, created_at DESC").fetchall()
        streak = _compute_streak(conn)
        books = []
        for r in rows:
            bid = r["id"]
            if bid in lemma_map:
                raw_json, ucnt = lemma_map[bid]
                try:
                    lemmas = json.loads(raw_json)
                except Exception:
                    lemmas = []
                seen_set = enc_sets.get(r["lang"], set())
                k_set = known_sets.get(r["lang"], set())
                seen_cnt = sum(1 for lem in lemmas if lem in seen_set or lem in k_set)
                known_cnt = sum(1 for lem in lemmas if lem in k_set)
                books.append(_serialize_book(r, bm_counts.get(bid, 0), ucnt, seen_cnt, known_cnt, True))
            else:
                books.append(_serialize_book(r, bm_counts.get(bid, 0), 0, 0, 0, False))
    return {"books": books, "stats": streak}


def get_book(book_id: str) -> dict[str, Any] | None:
    with library_db() as conn:
        row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
        if not row:
            return None
        cnt = conn.execute("SELECT COUNT(*) FROM bookmarks WHERE book_id = ?", (book_id,)).fetchone()[0]
        lrow = conn.execute("SELECT lemmas_json, unique_count FROM book_lemmas WHERE book_id = ?", (book_id,)).fetchone()
        if lrow:
            try:
                lemmas = json.loads(lrow["lemmas_json"])
            except Exception:
                lemmas = []
            enc_sets = _load_encounter_sets(conn)
            known_sets = _load_known_sets(conn)
            seen_set = enc_sets.get(row["lang"], set())
            k_set = known_sets.get(row["lang"], set())
            seen_cnt = sum(1 for lem in lemmas if lem in seen_set or lem in k_set)
            known_cnt = sum(1 for lem in lemmas if lem in k_set)
            return _serialize_book(row, int(cnt), int(lrow["unique_count"]), seen_cnt, known_cnt, True)
        return _serialize_book(row, int(cnt), 0, 0, 0, False)


def get_book_raw(book_id: str) -> dict[str, Any] | None:
    with library_db() as conn:
        row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
        return dict(row) if row else None


# --- EPUB metadata & cover extraction ---

def _resolve_zip_path(base_dir: str, href: str) -> str:
    clean = href.split("#", 1)[0].split("?", 1)[0]
    parts = (f"{base_dir}/{clean}" if base_dir else clean).split("/")
    out: list[str] = []
    for p in parts:
        if not p or p == ".":
            continue
        if p == "..":
            if out:
                out.pop()
        else:
            out.append(p)
    return "/".join(out)


def _inspect_epub(file_path: Path, book_id: str) -> dict[str, Any]:
    title = ""
    author = ""
    total_pages = 1
    cover_path = ""
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            names = set(zf.namelist())
            if "META-INF/container.xml" not in names:
                return {"title": title, "author": author, "total_pages": total_pages, "cover_path": cover_path}
            container = ET.fromstring(zf.read("META-INF/container.xml"))
            rootfile = next((e for e in container.iter() if e.tag.endswith("rootfile")), None)
            if rootfile is None:
                return {"title": title, "author": author, "total_pages": total_pages, "cover_path": cover_path}
            opf_path = rootfile.attrib.get("full-path", "")
            if opf_path not in names:
                return {"title": title, "author": author, "total_pages": total_pages, "cover_path": cover_path}
            opf_dir = opf_path.rsplit("/", 1)[0] if "/" in opf_path else ""
            opf = ET.fromstring(zf.read(opf_path))

            cover_id = ""
            for elem in opf.iter():
                tag = elem.tag.rsplit("}", 1)[-1]
                if tag == "title" and not title and elem.text:
                    title = elem.text.strip()
                elif tag == "creator" and not author and elem.text:
                    author = elem.text.strip()
                elif tag == "meta" and elem.attrib.get("name") == "cover":
                    cover_id = elem.attrib.get("content", "")

            spine_items = [e for e in opf.iter() if e.tag.rsplit("}", 1)[-1] == "itemref"]
            total_pages = max(1, len(spine_items))

            # Locate cover image in manifest
            manifest_items = [e for e in opf.iter() if e.tag.rsplit("}", 1)[-1] == "item"]
            cover_href = ""
            cover_mime = ""
            for it in manifest_items:
                props = it.attrib.get("properties", "")
                iid = it.attrib.get("id", "")
                mt = it.attrib.get("media-type", "")
                if "cover-image" in props or (cover_id and iid == cover_id and mt.startswith("image/")):
                    cover_href = it.attrib.get("href", "")
                    cover_mime = mt
                    break
            if not cover_href:
                for it in manifest_items:
                    href = it.attrib.get("href", "")
                    mt = it.attrib.get("media-type", "")
                    if mt.startswith("image/") and "cover" in href.lower():
                        cover_href = href
                        cover_mime = mt
                        break

            if cover_href:
                resolved = _resolve_zip_path(opf_dir, cover_href)
                if resolved in names:
                    ext = ".png" if "png" in cover_mime else (".webp" if "webp" in cover_mime else ".jpg")
                    dest = COVERS_DIR / f"{book_id}{ext}"
                    dest.write_bytes(zf.read(resolved))
                    cover_path = str(dest)
    except Exception:
        pass
    return {"title": title, "author": author, "total_pages": total_pages, "cover_path": cover_path}


# --- PDF metadata, cover rendering, TOC & page extraction (PyMuPDF) ---

def _inspect_pdf(file_path: Path, book_id: str) -> dict[str, Any]:
    import pymupdf as fitz

    title = ""
    author = ""
    total_pages = 1
    cover_path = ""
    doc = fitz.open(file_path)
    try:
        meta = doc.metadata or {}
        title = (meta.get("title") or "").strip()
        author = (meta.get("author") or "").strip()
        total_pages = max(1, len(doc))
        if len(doc) > 0:
            page = doc[0]
            # Render crisp cover thumbnail (~380px wide)
            scale = min(1.5, 380.0 / max(page.rect.width, 1.0))
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            dest = COVERS_DIR / f"{book_id}.png"
            pix.save(str(dest))
            cover_path = str(dest)
    finally:
        doc.close()
    return {"title": title, "author": author, "total_pages": total_pages, "cover_path": cover_path}


def _clean_pdf_text(raw: str) -> str:
    # Rejoin hyphenated line breaks and normalize excessive blank lines
    text = re.sub(r"-\n([a-zA-ZáéíóúüñÁÉÍÓÚÜÑ])", r"\1", raw)
    lines = [ln.strip() for ln in text.splitlines()]
    paras: list[str] = []
    buf: list[str] = []
    for ln in lines:
        if not ln:
            if buf:
                paras.append(" ".join(buf))
                buf = []
        else:
            buf.append(ln)
    if buf:
        paras.append(" ".join(buf))
    return "\n\n".join(paras)


def get_pdf_page_text(book_id: str, page_num: int) -> dict[str, Any]:
    raw = get_book_raw(book_id)
    if not raw:
        raise FileNotFoundError("Book not found")
    if raw["format"] in ("story", "text"):
        return {
            "bookId": book_id,
            "page": 1,
            "totalPages": 1,
            "text": raw["text_content"],
            "lang": raw["lang"],
        }
    if raw["format"] != "pdf":
        raise ValueError("Not a PDF or text book")

    import pymupdf as fitz

    doc = fitz.open(raw["file_path"])
    try:
        total = max(1, len(doc))
        clamped = max(1, min(total, page_num))
        page = doc[clamped - 1]
        # Extract text blocks in natural reading order
        blocks = page.get_text("blocks")
        blocks.sort(key=lambda b: (round(b[1] / 12), b[0]))
        parts = [b[4].strip() for b in blocks if len(b) >= 5 and isinstance(b[4], str) and b[4].strip()]
        text = _clean_pdf_text("\n\n".join(parts))
        if not text:
            text = _clean_pdf_text(page.get_text("text"))
        return {
            "bookId": book_id,
            "page": clamped,
            "totalPages": total,
            "text": text,
            "lang": raw["lang"],
        }
    finally:
        doc.close()


def get_pdf_page_png(book_id: str, page_num: int) -> bytes:
    raw = get_book_raw(book_id)
    if not raw or raw["format"] != "pdf":
        raise FileNotFoundError("PDF not found")
    import pymupdf as fitz

    doc = fitz.open(raw["file_path"])
    try:
        clamped = max(1, min(len(doc), page_num))
        page = doc[clamped - 1]
        scale = min(2.0, 1100.0 / max(page.rect.width, 1.0))
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        return pix.tobytes("png")
    finally:
        doc.close()


def get_pdf_toc(book_id: str) -> list[dict[str, Any]]:
    raw = get_book_raw(book_id)
    if not raw or raw["format"] != "pdf":
        return []
    import pymupdf as fitz

    doc = fitz.open(raw["file_path"])
    try:
        toc = doc.get_toc() or []
        return [{"level": int(lvl), "label": str(title).strip(), "page": int(pg)} for lvl, title, pg in toc[:200]]
    finally:
        doc.close()


# --- Upload & Save Books ---

def save_uploaded_book(content: bytes, filename: str, lang: str, title_override: str = "", author_override: str = "") -> dict[str, Any]:
    _ensure_dirs()
    ext = Path(filename).suffix.lower()
    if ext not in {".epub", ".pdf"}:
        raise ValueError("Only .epub and .pdf files are supported.")
    fmt = "pdf" if ext == ".pdf" else "epub"

    digest = hashlib.sha256(content).hexdigest()[:16]
    book_id = f"{fmt}-{digest}"

    # If the exact file already exists, update its language/timestamp and return it cleanly
    existing = get_book(book_id)
    if existing:
        with library_db() as conn:
            conn.execute("UPDATE books SET lang = ?, last_opened_at = ? WHERE id = ?", (lang, int(time.time()), book_id))
        return get_book(book_id)  # type: ignore[return-value]

    dest = BOOKS_DIR / f"{book_id}{ext}"
    dest.write_bytes(content)

    info = _inspect_pdf(dest, book_id) if fmt == "pdf" else _inspect_epub(dest, book_id)
    fallback_title = Path(filename).stem.replace("_", " ").replace("-", " ").strip() or "Untitled Book"
    title = title_override.strip() or info["title"] or fallback_title
    author = author_override.strip() or info["author"] or ""
    now = int(time.time())

    with library_db() as conn:
        conn.execute(
            """
            INSERT INTO books (id, title, author, lang, format, filename, file_path, cover_path, total_pages, current_page, progress_pct, last_opened_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0.0, ?, ?)
            """,
            (book_id, title, author, lang, fmt, filename, str(dest), info["cover_path"], info["total_pages"], now, now),
        )
    try:
        scan_full_book(book_id, force=True)
    except Exception:
        pass
    return get_book(book_id)  # type: ignore[return-value]


def save_text_book(title: str, text: str, lang: str, author: str = "") -> dict[str, Any]:
    now = int(time.time())
    book_id = f"text-{uuid.uuid4().hex[:12]}"
    clean_title = title.strip() or "Untitled Passage"
    with library_db() as conn:
        conn.execute(
            """
            INSERT INTO books (id, title, author, lang, format, text_content, total_pages, current_page, progress_pct, last_opened_at, created_at)
            VALUES (?, ?, ?, ?, 'text', ?, 1, 1, 0.0, ?, ?)
            """,
            (book_id, clean_title, author.strip(), lang, text.strip(), now, now),
        )
    try:
        scan_full_book(book_id, force=True)
    except Exception:
        pass
    return get_book(book_id)  # type: ignore[return-value]


def update_book_progress(
    book_id: str,
    current_page: int | None = None,
    total_pages: int | None = None,
    last_cfi: str | None = None,
    progress_pct: float | None = None,
) -> dict[str, Any] | None:
    now = int(time.time())
    today_str = date.today().isoformat()
    with library_db() as conn:
        row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
        if not row:
            return None
        new_total = max(1, int(total_pages if total_pages is not None else row["total_pages"]))
        new_page = max(1, int(current_page if current_page is not None else row["current_page"]))
        new_cfi = last_cfi if last_cfi is not None else row["last_cfi"]
        if progress_pct is not None:
            new_pct = max(0.0, min(100.0, float(progress_pct)))
        else:
            new_pct = round(min(100.0, (new_page / new_total) * 100.0), 1)
        conn.execute(
            """
            UPDATE books
            SET current_page = ?, total_pages = ?, last_cfi = ?, progress_pct = ?, last_opened_at = ?
            WHERE id = ?
            """,
            (new_page, new_total, new_cfi, new_pct, now, book_id),
        )
        # Track daily reading activity for streak badge
        conn.execute(
            """
            INSERT INTO reading_activity (day, pages_read, lookups)
            VALUES (?, 1, 0)
            ON CONFLICT(day) DO UPDATE SET pages_read = pages_read + 1
            """,
            (today_str,),
        )
    return get_book(book_id)


def delete_book(book_id: str) -> bool:
    raw = get_book_raw(book_id)
    if not raw:
        return False
    for p in (raw.get("file_path"), raw.get("cover_path")):
        if p:
            try:
                Path(p).unlink(missing_ok=True)
            except Exception:
                pass
    with library_db() as conn:
        conn.execute("DELETE FROM books WHERE id = ?", (book_id,))
    return True


def restore_starter_stories() -> list[dict[str, Any]]:
    with library_db() as conn:
        _seed_samples(conn)
    for s in SAMPLES:
        scan_full_book(s["id"])
    return list_books()["books"]


# --- Whole-Book Unique Lemma Scanner (EPUB, PDF, Story/Text) ---

TAG_STRIP_RE = re.compile(r"<(script|style|nav|svg)\b[^>]*>.*?</\1>", flags=re.IGNORECASE | re.DOTALL)
HTML_TAG_RE = re.compile(r"<[^>]+>")


def _extract_full_epub_text(file_path: Path) -> str:
    texts: list[str] = []
    with zipfile.ZipFile(file_path, "r") as zf:
        names = set(zf.namelist())
        if "META-INF/container.xml" in names:
            container = ET.fromstring(zf.read("META-INF/container.xml"))
            rootfile = next((e for e in container.iter() if e.tag.endswith("rootfile")), None)
            opf_path = rootfile.attrib.get("full-path", "") if rootfile is not None else ""
            if opf_path and opf_path in names:
                opf_dir = opf_path.rsplit("/", 1)[0] if "/" in opf_path else ""
                opf = ET.fromstring(zf.read(opf_path))
                manifest = {}
                for it in opf.iter():
                    if it.tag.rsplit("}", 1)[-1] == "item":
                        manifest[it.attrib.get("id", "")] = it.attrib
                for ref in opf.iter():
                    if ref.tag.rsplit("}", 1)[-1] != "itemref":
                        continue
                    it = manifest.get(ref.attrib.get("idref", ""))
                    if not it:
                        continue
                    mt = it.attrib.get("media-type", "") if hasattr(it, "attrib") else it.get("media-type", "")
                    href = it.get("href", "")
                    if not href or not re.search(r"xhtml|html", mt, re.I):
                        continue
                    resolved = _resolve_zip_path(opf_dir, href)
                    if resolved in names:
                        raw_html = zf.read(resolved).decode("utf-8", errors="replace")
                        cleaned = TAG_STRIP_RE.sub(" ", raw_html)
                        cleaned = html.unescape(HTML_TAG_RE.sub(" ", cleaned))
                        cleaned = re.sub(r"\s+", " ", cleaned).strip()
                        if cleaned:
                            texts.append(cleaned)
        if not texts:
            # Fallback: scan any xhtml/html files in zip
            for name in sorted(names):
                if name.lower().endswith((".xhtml", ".html", ".htm")):
                    raw_html = zf.read(name).decode("utf-8", errors="replace")
                    cleaned = html.unescape(HTML_TAG_RE.sub(" ", TAG_STRIP_RE.sub(" ", raw_html)))
                    cleaned = re.sub(r"\s+", " ", cleaned).strip()
                    if cleaned:
                        texts.append(cleaned)
    return "\n\n".join(texts)


def _extract_full_pdf_text(file_path: Path) -> str:
    import pymupdf as fitz

    doc = fitz.open(file_path)
    parts: list[str] = []
    try:
        for page in doc:
            txt = (page.get_text("text") or "").strip()
            if txt:
                parts.append(txt)
    finally:
        doc.close()
    return "\n\n".join(parts)


def _scan_text_by_lang(lang: str, text: str) -> list[str]:
    if not text.strip():
        return []
    lemmas: set[str] = set()
    # Process in 40k-char chunks so even huge novels scan smoothly
    for start in range(0, len(text), 40000):
        chunk = text[start : start + 40000]
        if lang == "zh":
            res = scan_chinese(chunk)
        elif lang == "ja":
            res = scan_japanese(chunk)
        elif lang == "ar":
            res = scan_arabic(chunk)
        elif lang == "fr":
            res = scan_french(chunk)
        elif lang == "la":
            res = scan_latin(chunk)
        else:
            res = scan_spanish(chunk)
        lemmas.update(res.get("lemmas", []))
    return sorted(lemmas)


def scan_full_book(book_id: str, force: bool = False) -> dict[str, Any]:
    """Scan all unique base lemmas across an entire EPUB, PDF, or story and store in SQLite."""
    raw = get_book_raw(book_id)
    if not raw:
        raise FileNotFoundError("Book not found")

    if not force:
        with library_db() as conn:
            cached = conn.execute("SELECT lemmas_json, unique_count FROM book_lemmas WHERE book_id = ?", (book_id,)).fetchone()
            if cached:
                lemmas = json.loads(cached["lemmas_json"])
                enc_sets = _load_encounter_sets(conn)
                seen = sum(1 for l in lemmas if l in enc_sets.get(raw["lang"], set()))
                return {"bookId": book_id, "lang": raw["lang"], "lemmas": lemmas, "uniqueWords": int(cached["unique_count"]), "seenBefore": seen}

    fmt = raw["format"]
    if fmt == "epub" and raw.get("file_path") and Path(raw["file_path"]).exists():
        full_text = _extract_full_epub_text(Path(raw["file_path"]))
    elif fmt == "pdf" and raw.get("file_path") and Path(raw["file_path"]).exists():
        full_text = _extract_full_pdf_text(Path(raw["file_path"]))
    else:
        full_text = raw.get("text_content", "")

    lemmas = _scan_text_by_lang(raw["lang"], full_text)
    now = int(time.time())
    with library_db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO book_lemmas (book_id, lemmas_json, unique_count, updated_at) VALUES (?, ?, ?, ?)",
            (book_id, json.dumps(lemmas, ensure_ascii=False), len(lemmas), now),
        )
        enc_sets = _load_encounter_sets(conn)
        seen = sum(1 for l in lemmas if l in enc_sets.get(raw["lang"], set()))
    return {"bookId": book_id, "lang": raw["lang"], "lemmas": lemmas, "uniqueWords": len(lemmas), "seenBefore": seen}


# --- Persistent Cross-Book Word Encounter Memory ---

def get_encounters(lang: str) -> dict[str, Any]:
    with library_db() as conn:
        rows = conn.execute("SELECT lemma, count FROM encounters WHERE lang = ?", (lang,)).fetchall()
    mapping = {r["lemma"]: int(r["count"]) for r in rows}
    return {"lang": lang, "encounters": mapping, "total": len(mapping)}


def record_encounter(lang: str, lemma: str) -> dict[str, Any]:
    clean = lemma.strip()
    if not clean:
        return {"lang": lang, "lemma": "", "previousCount": 0, "count": 0}
    now = int(time.time())
    with library_db() as conn:
        row = conn.execute("SELECT count FROM encounters WHERE lang = ? AND lemma = ?", (lang, clean)).fetchone()
        prev = int(row["count"]) if row else 0
        new_count = prev + 1
        conn.execute(
            "INSERT OR REPLACE INTO encounters (lang, lemma, count, last_seen_at) VALUES (?, ?, ?, ?)",
            (lang, clean, new_count, now),
        )
    return {"lang": lang, "lemma": clean, "previousCount": prev, "count": new_count}


# --- Persistent Known Words, Mark Page Known & Immersion Milestones Dashboard ---

MILESTONE_TIERS = {
    "es": [("A1", 500), ("A2", 1200), ("B1", 2500), ("B2", 5000), ("C1", 9000), ("C2", 15000)],
    "fr": [("A1", 500), ("A2", 1200), ("B1", 2500), ("B2", 5000), ("C1", 9000), ("C2", 15000)],
    "la": [("Novice", 400), ("Caesar", 1000), ("Cicero", 2200), ("Virgil", 4000), ("Tacitus", 7000), ("Scholar", 12000)],
    "zh": [("HSK 1", 300), ("HSK 2", 800), ("HSK 3", 1500), ("HSK 4", 3000), ("HSK 5", 5000), ("HSK 6", 9000)],
    "ja": [("JLPT N5", 800), ("JLPT N4", 1500), ("JLPT N3", 3000), ("JLPT N2", 6000), ("JLPT N1", 10000), ("Fluent", 18000)],
    "ar": [("A1", 500), ("A2", 1200), ("B1", 2500), ("B2", 5000), ("C1", 9000), ("Literary", 15000)],
}


def set_known_word(lang: str, lemma: str, is_known: bool) -> dict[str, Any]:
    clean = lemma.strip()
    if not clean:
        return {"ok": False}
    now = int(time.time())
    with library_db() as conn:
        if is_known:
            conn.execute("INSERT OR REPLACE INTO known_words (lang, lemma, marked_at) VALUES (?, ?, ?)", (lang, clean, now))
        else:
            conn.execute("DELETE FROM known_words WHERE lang = ? AND lemma = ?", (lang, clean))
    return {"ok": True, "lang": lang, "lemma": clean, "known": is_known}


def mark_words_known_batch(lang: str, lemmas: list[str], words_read: int = 0) -> dict[str, Any]:
    clean_list = [w.strip() for w in dict.fromkeys(lemmas) if w and w.strip()]
    now = int(time.time())
    today_str = date.today().isoformat()
    added = 0
    with library_db() as conn:
        existing = {r["lemma"] for r in conn.execute("SELECT lemma FROM known_words WHERE lang = ?", (lang,)).fetchall()}
        new_rows = [(lang, w, now) for w in clean_list if w not in existing]
        if new_rows:
            conn.executemany("INSERT OR IGNORE INTO known_words (lang, lemma, marked_at) VALUES (?, ?, ?)", new_rows)
            added = len(new_rows)
        # Also record them as encountered so "seen before" stays consistent
        enc_rows = [(lang, w, 1, now) for w in clean_list]
        if enc_rows:
            conn.executemany("INSERT OR IGNORE INTO encounters (lang, lemma, count, last_seen_at) VALUES (?, ?, ?, ?)", enc_rows)
        read_inc = max(0, int(words_read or len(clean_list)))
        conn.execute(
            """
            INSERT INTO reading_activity (day, pages_read, lookups, words_read)
            VALUES (?, 1, 0, ?)
            ON CONFLICT(day) DO UPDATE SET pages_read = pages_read + 1, words_read = words_read + ?
            """,
            (today_str, read_inc, read_inc),
        )
        total_known = conn.execute("SELECT COUNT(*) FROM known_words WHERE lang = ?", (lang,)).fetchone()[0]
    return {"lang": lang, "newlyKnown": added, "totalKnown": int(total_known), "wordsReadAdded": read_inc}


def get_known_words(lang: str) -> list[str]:
    with library_db() as conn:
        return [r["lemma"] for r in conn.execute("SELECT lemma FROM known_words WHERE lang = ?", (lang,)).fetchall()]


def _milestone_for(lang: str, known_count: int) -> dict[str, Any]:
    tiers = MILESTONE_TIERS.get(lang, MILESTONE_TIERS["es"])
    current_label = "Beginner"
    prev_goal = 0
    next_label, next_goal = tiers[0]
    for label, goal in tiers:
        if known_count >= goal:
            current_label = label
            prev_goal = goal
        else:
            next_label, next_goal = label, goal
            break
    else:
        next_label, next_goal = "Mastery", tiers[-1][1]
    span = max(1, next_goal - prev_goal)
    pct = round(min(100.0, max(0.0, ((known_count - prev_goal) / span) * 100.0)), 1)
    return {
        "currentLevel": current_label,
        "nextLevel": next_label,
        "nextGoal": next_goal,
        "remaining": max(0, next_goal - known_count),
        "progressPct": pct,
        "tiers": [{"label": lbl, "goal": g, "reached": known_count >= g} for lbl, g in tiers],
    }


def get_immersion_stats() -> dict[str, Any]:
    today = date.today()
    last_14 = [(today - timedelta(days=i)).isoformat() for i in range(13, -1, -1)]
    with library_db() as conn:
        streak = _compute_streak(conn)
        act_rows = {
            r["day"]: {"pages": int(r["pages_read"] or 0), "words": int(r["words_read"] or 0)}
            for r in conn.execute("SELECT day, pages_read, words_read FROM reading_activity").fetchall()
        }
        total_words_read = sum(v["words"] for v in act_rows.values())
        total_pages_read = sum(v["pages"] for v in act_rows.values())

        per_lang: dict[str, Any] = {}
        for code in ("es", "fr", "la", "zh", "ar", "ja"):
            known_cnt = int(conn.execute("SELECT COUNT(*) FROM known_words WHERE lang = ?", (code,)).fetchone()[0])
            enc_cnt = int(conn.execute("SELECT COUNT(*) FROM encounters WHERE lang = ?", (code,)).fetchone()[0])
            books_cnt = int(conn.execute("SELECT COUNT(*) FROM books WHERE lang = ?", (code,)).fetchone()[0])
            per_lang[code] = {
                "knownWords": known_cnt,
                "encounteredWords": enc_cnt,
                "books": books_cnt,
                "milestone": _milestone_for(code, known_cnt),
            }

    daily = [
        {"day": d, "label": d[5:], "pages": act_rows.get(d, {}).get("pages", 0), "words": act_rows.get(d, {}).get("words", 0)}
        for d in last_14
    ]
    return {
        "streak": streak,
        "totalWordsRead": total_words_read,
        "totalPagesRead": total_pages_read,
        "dailyActivity": daily,
        "languages": per_lang,
    }


# --- Persistent Bookmarks ---

def list_bookmarks(book_id: str) -> list[dict[str, Any]]:
    with library_db() as conn:
        rows = conn.execute(
            "SELECT * FROM bookmarks WHERE book_id = ? ORDER BY created_at DESC",
            (book_id,),
        ).fetchall()
    return [
        {
            "id": r["id"],
            "bookId": r["book_id"],
            "label": r["label"],
            "pageNum": int(r["page_num"]),
            "cfi": r["cfi"],
            "excerpt": r["excerpt"],
            "note": r["note"],
            "createdAt": int(r["created_at"]),
        }
        for r in rows
    ]


def add_bookmark(
    book_id: str,
    label: str,
    page_num: int = 1,
    cfi: str = "",
    excerpt: str = "",
    note: str = "",
) -> dict[str, Any]:
    bm_id = f"bm-{uuid.uuid4().hex[:10]}"
    now = int(time.time())
    with library_db() as conn:
        # Avoid exact duplicate on same page/CFI
        existing = conn.execute(
            "SELECT id FROM bookmarks WHERE book_id = ? AND ((? != '' AND cfi = ?) OR (? = '' AND page_num = ?))",
            (book_id, cfi, cfi, cfi, page_num),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE bookmarks SET label = ?, excerpt = ?, note = ?, created_at = ? WHERE id = ?",
                (label, excerpt[:240], note[:400], now, existing["id"]),
            )
            bm_id = existing["id"]
        else:
            conn.execute(
                """
                INSERT INTO bookmarks (id, book_id, label, page_num, cfi, excerpt, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (bm_id, book_id, label, page_num, cfi, excerpt[:240], note[:400], now),
            )
    return {
        "id": bm_id,
        "bookId": book_id,
        "label": label,
        "pageNum": page_num,
        "cfi": cfi,
        "excerpt": excerpt[:240],
        "note": note[:400],
        "createdAt": now,
    }


def delete_bookmark(book_id: str, bookmark_id: str) -> bool:
    with library_db() as conn:
        cur = conn.execute("DELETE FROM bookmarks WHERE id = ? AND book_id = ?", (bookmark_id, book_id))
        return cur.rowcount > 0
